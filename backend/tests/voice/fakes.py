"""Local stand-ins for the Sarvam sockets and chat endpoint, and for the phone transport."""

import asyncio
import base64
import json
from pathlib import Path

from aiohttp import WSMsgType, web
from piopiy.audio.vad.vad_analyzer import VADAnalyzer, VADParams
from piopiy.frames.frames import InputAudioRawFrame, StartFrame
from piopiy.transports.base_input import BaseInputTransport
from piopiy.transports.base_output import BaseOutputTransport
from piopiy.transports.base_transport import BaseTransport, TransportParams

REPLY_AUDIO = b"\x11\x01" * 2400  # 100 ms at 24 kHz
# The language codes and voices Sarvam publishes: anything else is refused, as the real one would.
LISTS = json.loads((Path(__file__).parents[1] / "fixtures" / "sarvam_lists.json").read_text())
HOLD = {"hold": True}  # in a model reply: stop here until the test sets `released`


async def until(predicate, timeout: float = 10.0):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


def yes_no(probability: float) -> dict:
    return {"type": "noul", "noul": probability}


def chosen(question: dict, option: str, probability: float = 0.95) -> dict:
    """A `choice` answer, with the rest of the probability shared among the other options."""
    others = [key for key in question["criteria"] if key != option]
    shares = {key: (1 - probability) / len(others) for key in others}
    return {
        "type": "choice",
        "choice": option,
        "confidence": probability,
        "probabilities": shares | {option: probability},
    }


def unsure(question: dict) -> dict:
    if question["type"] == "noul":
        return yes_no(0.5)
    return chosen(question, next(iter(question["criteria"])), 0.4)


def refusal_of(body: dict, headers) -> str | None:
    """Why the real service would refuse this request, going by its documentation."""
    if not headers.get("api-subscription-key"):
        return "no key"
    if body.get("model") not in ("sarvam-prism", "clef"):
        return "unknown model"
    if set(body) != {"model", "state", "questions"} or body["state"] is None or not body["questions"]:
        return "state and questions are required, and nothing else is taken"
    for question in body["questions"].values():
        if set(question) - {"type", "instructions", "criteria"}:
            return "unknown key in a question"
        if question["type"] == "choice" and not 2 <= len(question.get("criteria", {})) <= 255:
            return "a choice takes 2 to 255 options"
        if question["type"] == "noul" and not question.get("instructions"):
            return "a noul needs instructions"
        if question["type"] not in ("noul", "choice", "score"):
            return "unknown type"
    return None


def text_reply(text: str) -> list[dict]:
    return [{"content": text[:4]}, {"content": text[4:]}]


def tool_reply(name: str, arguments: dict) -> list[dict]:
    call = {
        "index": 0,
        "id": "call_1",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }
    return [{"tool_calls": [call]}]


class FakeSarvam:
    def __init__(self):
        self.stt_connections, self.stt_messages = [], []
        self.tts_connections, self.tts_messages = [], []
        self.llm_requests = []
        self.llm_replies: list[list[dict]] = []
        self.llm_errors: list[int | None] = []  # per request: an HTTP status, or None to answer
        self.llm_delay = 0.0
        self.silent_on = ""
        self.tts_delay = 0.0  # before the sound of each sentence
        self.tts_fails_on = ""  # a sentence with these words gets an error and no sound
        self.reply_audio = REPLY_AUDIO
        self.transcript = "मैंने breakfast कर लिया"
        self.stt_error = None  # (event dict, close code) sent on connect
        self.tts_completes = True
        self.stt_ends_every_session = False  # `session.end` on connect, socket left open
        self.stt_after_first_turn = None  # one raw message, socket left open
        self.tts_first_reply = None  # one raw message in place of the first audio
        self.refused: list[tuple[str, str]] = []
        self.released = asyncio.Event()
        # The Decisions API. `decide` answers one question; `decision_delay`, `decision_status`
        # and `decision_raw` make it slow, refused or malformed.
        self.decision_requests = []
        self.decision_peers = []  # the client port of each request, warm-up included
        self.decide = unsure
        self.decision_delay = 0.0
        self.decision_status = 200
        self.decision_raw: str | None = None
        self._runner = None

    async def start(self):
        app = web.Application()
        app.router.add_get("/speech-to-text-realtime/ws", self._stt)
        app.router.add_get("/text-to-speech/ws", self._tts)
        app.router.add_post("/v2/chat/completions", self._chat)
        app.router.add_post("/v2/systemone", self._decisions)
        app.router.add_route("HEAD", "/v2/systemone", self._warm)
        self._runner = web.AppRunner(app, shutdown_timeout=0.2)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        port = self._runner.addresses[0][1]
        self.stt_url = f"ws://127.0.0.1:{port}/speech-to-text-realtime/ws"
        self.tts_url = f"ws://127.0.0.1:{port}/text-to-speech/ws"
        self.llm_url = f"http://127.0.0.1:{port}/v2"
        self.decision_url = f"{self.llm_url}/systemone"

    async def stop(self):
        await self._runner.cleanup()

    async def _socket(self, request, connections):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        connections.append(
            {"query": dict(request.query), "headers": dict(request.headers), "ws": ws}
        )
        return ws

    async def _stt(self, request):
        ws = await self._socket(request, self.stt_connections)
        code = request.query.get("language_code")
        if code not in LISTS["stt_realtime_language_code"]:
            self.refused.append(("speech to text language", code))
            await ws.close(code=4000)
            return ws
        if self.stt_error:
            event, code = self.stt_error
            if event:
                await ws.send_json(event)
            await ws.close(code=code)
            return ws
        await ws.send_json({"event": "session.begin"})
        if self.stt_ends_every_session:
            await ws.send_json({"event": "session.end"})
        async for message in ws:
            if message.type != WSMsgType.TEXT:
                continue
            data = json.loads(message.data)
            self.stt_messages.append(data)
            if data["event"] == "speech_end":
                await ws.send_json({"event": "transcript.partial", "text": self.transcript[:3]})
                await ws.send_json({"event": "transcript.final", "text": self.transcript})
                if self.stt_after_first_turn:
                    raw, self.stt_after_first_turn = self.stt_after_first_turn, None
                    await ws.send_str(raw)
            elif data["event"] == "end":
                await ws.send_json({"event": "session.end", "audio_duration_s": 1})
        return ws

    async def _tts(self, request):
        ws = await self._socket(request, self.tts_connections)
        async for message in ws:
            if message.type != WSMsgType.TEXT:
                continue
            data = json.loads(message.data)
            self.tts_messages.append(data)
            if data["type"] == "config" and (refused := self._refused_voice(data["data"])):
                self.refused += refused
                await ws.send_json({"type": "error", "data": {"code": 422}})
                await ws.close()
            elif data["type"] == "text" and self.tts_first_reply:
                raw, self.tts_first_reply = self.tts_first_reply, None
                await ws.send_str(raw)
            elif data["type"] == "text" and self.tts_fails_on and self.tts_fails_on in data["data"]["text"]:
                await ws.send_json({"type": "error", "data": {"code": 500}})
            elif data["type"] == "text":
                await asyncio.sleep(self.tts_delay)
                silent = self.silent_on and self.silent_on in data["data"]["text"]
                audio = base64.b64encode(bytes(len(self.reply_audio)) if silent else self.reply_audio).decode()
                await ws.send_json(
                    {"type": "audio", "data": {"content_type": "audio/pcm", "audio": audio}}
                )
            elif data["type"] == "flush" and self.tts_completes:
                await ws.send_json({"type": "event", "data": {"event_type": "final"}})
        return ws

    def _refused_voice(self, config: dict) -> list[tuple[str, str]]:
        return [
            (f"text to speech {key}", config[key])
            for key, allowed in (("language_code", "tts_language_code"), ("speaker", "tts_speaker"))
            if config[key] not in LISTS[allowed]
        ]

    async def _warm(self, request):
        self.decision_peers.append(request.transport.get_extra_info("peername")[1])
        return web.Response(status=405)

    async def _decisions(self, request):
        self.decision_peers.append(request.transport.get_extra_info("peername")[1])
        body = await request.json()
        self.decision_requests.append({"headers": dict(request.headers), "body": body})
        await asyncio.sleep(self.decision_delay)
        if problem := refusal_of(body, request.headers):
            self.refused.append(("decisions", problem))
            return web.json_response({"error": {"message": problem}}, status=422)
        if self.decision_status != 200:
            return web.json_response({"error": {"message": "no"}}, status=self.decision_status)
        if self.decision_raw is not None:
            return web.Response(text=self.decision_raw, content_type="application/json")
        answers = {key: self.decide(question) for key, question in body["questions"].items()}
        usage = {"input_tokens": 100, "output_tokens": 0}
        return web.json_response({"model": body["model"], "answers": answers, "usage": usage})

    async def _chat(self, request):
        self.llm_requests.append({"headers": request.headers, "body": await request.json()})
        await asyncio.sleep(self.llm_delay)
        if self.llm_errors and (status := self.llm_errors.pop(0)):
            return web.json_response({"error": {"message": "unavailable"}}, status=status)
        deltas = self.llm_replies.pop(0) if self.llm_replies else text_reply("अच्छा जी।")
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        for delta in deltas:
            if delta is HOLD:
                await self.released.wait()
                continue
            chunk = {
                "id": "c1",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "sarvam",
                "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
            }
            await response.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await response.write(b"data: [DONE]\n\n")
        return response


class LoudnessVAD(VADAnalyzer):
    """Deterministic voice detection: any non-silent audio is speech."""

    def num_frames_required(self) -> int:
        return 320

    def voice_confidence(self, buffer) -> float:
        return 1.0 if any(buffer) else 0.0


class FakeInput(BaseInputTransport):
    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self.set_transport_ready(frame)
        self.ready = True

    async def feed(self, sample: bytes, milliseconds: int):
        for _ in range(milliseconds // 20):
            await self.push_audio_frame(InputAudioRawFrame(sample * 320, 16000, 1))
            await asyncio.sleep(0.002)


class FakeOutput(BaseOutputTransport):
    def __init__(self, params, **kwargs):
        super().__init__(params, **kwargs)
        self.audio = bytearray()

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self.set_transport_ready(frame)

    async def write_audio_frame(self, frame):
        self.audio += frame.audio
        await asyncio.sleep(0.005)
        return True


class FakeTransport(BaseTransport):
    def __init__(self, stop_secs: float = 0.7):
        super().__init__()
        params = TransportParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            audio_in_sample_rate=16000,
            audio_out_sample_rate=24000,
            vad_analyzer=LoudnessVAD(
                params=VADParams(stop_secs=stop_secs, start_secs=0.2, min_volume=0.0)
            ),
        )
        self._input = FakeInput(params)
        self._output = FakeOutput(params)
        self._input.ready = False
        self._register_event_handler("on_first_participant_joined")
        self._register_event_handler("on_participant_disconnected")

    def input(self):
        return self._input

    def output(self):
        return self._output

    async def join(self):
        await self._call_event_handler("on_first_participant_joined", "parent")

    async def leave(self):
        await self._call_event_handler("on_participant_disconnected", "parent")
