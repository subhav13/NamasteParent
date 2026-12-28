"""Pipeline services for Saaras (speech to text), Sarvam 105B and Bulbul (text to speech)."""

import asyncio
import base64
import json
import time
import uuid
from collections.abc import AsyncGenerator
from urllib.parse import urlencode

# The OpenAI SDK imports its resource tree on first use. Left lazy, that freezes the event
# loop (and so the call audio) on the first reply.
import openai.resources.chat.completions  # noqa: F401
from openai import AsyncOpenAI, AuthenticationError, NotFoundError, Omit, PermissionDeniedError
from piopiy.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMTextFrame,
    StartFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from piopiy.processors.frame_processor import FrameDirection
from piopiy.services.openai.llm import OpenAILLMService
from piopiy.services.stt_service import STTService
from piopiy.services.tts_service import TTSService
from piopiy.utils.text.base_text_aggregator import Aggregation, AggregationType
from piopiy.utils.text.simple_text_aggregator import SimpleTextAggregator
from piopiy.utils.time import time_now_iso8601
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.protocol import State

from app import languages
from app.logger import logger
from app.services.speech import TTS_URL
from app.voice import spoken
from app.voice.bounded import turns
from app.voice.session import OUTPUT_BLOCKS, CallSession, HouseLine, QuestionAudio, SpokenTextTracker

STT_URL = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
AUTH_HEADER = "api-subscription-key"

MAX_RECONNECTS = 3
RECONNECT_DELAY = 0.5

# A parent waits on the line while the model thinks, so give up on a reply quickly.
LLM_TIMEOUT_SECONDS = 6
MAX_LLM_FAILURES = 2  # in a row

# Hindi, Bengali, Punjabi and Odia end a sentence with a danda.
DANDAS = ("।", "॥")


class SentenceAggregator(SimpleTextAggregator):
    """The SDK finds sentence ends with NLTK, which does not know the danda. Without this, a reply
    that uses it is spoken only once the model has written all of it."""

    async def _check_sentence_with_lookahead(self, char: str) -> Aggregation | None:
        if char not in DANDAS:
            return await super()._check_sentence_with_lookahead(char)
        sentence, self._text, self._needs_lookahead = self._text, "", False
        return Aggregation(text=sentence.strip(" "), type=AggregationType.SENTENCE)


def _rejected_key(error: Exception) -> bool:
    return isinstance(error, InvalidStatus) and error.response.status_code in (401, 403)


async def _send_json(ws: ClientConnection | None, message: dict) -> None:
    if ws is None:
        return
    try:
        await ws.send(json.dumps(message))
    except ConnectionClosed:
        pass  # the reader notices and reconnects


class SaarasRealtimeSTTService(STTService):
    """Saaras realtime socket with manual endpointing: the local VAD owns every turn."""

    # Silero confirms speech about 0.2 s after it starts, so replay a little history.
    PRE_ROLL_SECONDS = 0.5
    CHUNK_BYTES = 3200  # 100 ms of 16 kHz PCM
    PING_SECONDS = 15
    FATAL_CODES = ("invalid_request", "invalid_model", "invalid_subscription_key")
    FATAL_CLOSE_CODES = (1003, 4000)  # bad key or quota, bad parameters: retrying cannot help

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        language_code: str,
        mode: str,
        url: str | None = None,
        sample_rate: int = 16000,
        **kwargs,
    ):
        super().__init__(sample_rate=sample_rate, **kwargs)
        self.set_model_name(model)
        self._api_key = api_key
        query = {
            "model": model,
            "language_code": languages.with_or_in(language_code),
            "mode": mode,
            "stream_type": "fast",
            "endpointing": "manual",
            "encoding": "linear16",
            "sample_rate": sample_rate,
        }
        self._url = f"{url or STT_URL}?{urlencode(query)}"
        self._pre_roll = bytearray()
        self._pre_roll_bytes = int(sample_rate * 2 * self.PRE_ROLL_SECONDS)
        self._speaking = False
        self._closing = False
        self._ws: ClientConnection | None = None
        self._reader: asyncio.Task | None = None
        self._pinger: asyncio.Task | None = None

    async def start(self, frame: StartFrame):
        await super().start(frame)
        if await self._open():
            self._reader = self.create_task(self._read_and_reconnect())
            self._pinger = self.create_task(self._ping())

    async def stop(self, frame: EndFrame):
        await super().stop(frame)
        await self._close()

    async def cancel(self, frame: CancelFrame):
        await super().cancel(frame)
        await self._close()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, VADUserStartedSpeakingFrame):
            self._speaking = True
            await self._begin_utterance()
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            self._speaking = False
            await _send_json(self._ws, {"event": "speech_end"})

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        if self._speaking and self._ws:
            await self._send_audio(audio)
        else:
            self._pre_roll += audio
            del self._pre_roll[: -self._pre_roll_bytes]
        yield None

    async def _begin_utterance(self) -> None:
        if not self._ws:
            return
        await _send_json(self._ws, {"event": "speech_start"})
        buffered = bytes(self._pre_roll)
        self._pre_roll.clear()
        for start in range(0, len(buffered), self.CHUNK_BYTES):
            await self._send_audio(buffered[start : start + self.CHUNK_BYTES])

    async def _send_audio(self, audio: bytes) -> None:
        payload = base64.b64encode(audio).decode("ascii")
        await _send_json(self._ws, {"event": "audio_input", "audio": payload})

    async def _fail(self, reason: str) -> None:
        """A call that cannot hear the parent must end, not carry on in silence."""
        self._closing = True
        await self.push_error(f"Speech to text unavailable: {reason}", fatal=True)

    async def _open(self) -> bool:
        """False only when retrying is pointless."""
        try:
            self._ws = await connect(
                self._url, additional_headers={AUTH_HEADER: self._api_key}, open_timeout=10
            )
        except Exception as e:
            self._ws = None
            if _rejected_key(e):
                await self._fail("the API key was rejected")
                return False
            logger.warning(f"[STT] Connection failed ({type(e).__name__}).")
            return True
        if self._speaking:
            await self._begin_utterance()
        return True

    async def _read_and_reconnect(self) -> None:
        failures = 0
        while not self._closing:
            if self._ws:
                ws, opened = self._ws, time.monotonic()
                try:
                    async for raw in ws:
                        if not await self._on_message(json.loads(raw)):
                            break
                except ConnectionClosed:
                    pass
                except Exception as e:
                    logger.warning(f"[STT] Reading failed ({type(e).__name__}).")
                # However reading stopped, this connection is finished: never send to it again.
                self._ws = None
                await ws.close()
                if self._closing:
                    return
                if ws.close_code in self.FATAL_CLOSE_CODES:
                    await self._fail(f"connection closed with code {ws.close_code}")
                    return
                if time.monotonic() - opened > 30:
                    failures = 0
            failures += 1
            if failures > MAX_RECONNECTS:
                await self._fail("could not reconnect")
                return
            await asyncio.sleep(RECONNECT_DELAY * 2 ** (failures - 1))
            if not await self._open():
                return

    async def _on_message(self, message: dict) -> bool:
        event = message.get("event")
        if event in ("transcript.partial", "transcript.final"):
            text = (message.get("text") or "").strip()
            if text:
                kind = TranscriptionFrame if event.endswith("final") else InterimTranscriptionFrame
                await self.push_frame(kind(text, self._user_id, time_now_iso8601()))
        elif event == "error":
            code = message.get("code")
            if code in self.FATAL_CODES:
                await self._fail(str(code))
                return False
            logger.warning(f"[STT] Server error: {code}.")
        return event != "session.end"

    async def _ping(self) -> None:
        while True:
            await asyncio.sleep(self.PING_SECONDS)
            await _send_json(self._ws, {"event": "ping"})

    async def _close(self) -> None:
        self._closing = True
        if self._pinger:
            await self.cancel_task(self._pinger)
            self._pinger = None
        if self._reader:
            if self._ws:
                await _send_json(self._ws, {"event": "end"})
                await asyncio.wait({self._reader}, timeout=1.0)
            await self.cancel_task(self._reader)
            self._reader = None
        if self._ws:
            await self._ws.close()
            self._ws = None


class BulbulTTSService(TTSService):
    """Bulbul streaming socket. A completion event after each flush ends the spoken turn."""

    PING_SECONDS = 20

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        voice: str,
        language_code: str,
        url: str | None = None,
        call_session: CallSession | None = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._text_aggregator = SentenceAggregator()  # the constructor argument is deprecated
        self.set_model_name(model)
        self.set_voice(voice)
        self._api_key = api_key
        self._language_code = language_code
        query = urlencode({"model": model, "send_completion_event": "true"})
        self._url = f"{url or TTS_URL}?{query}"
        self._ws: ClientConnection | None = None
        self._reader: asyncio.Task | None = None
        self._pinger: asyncio.Task | None = None
        self._unflushed = False  # text sent since the last flush
        self._pending = 0  # flushes still waiting for their completion event
        self._session = call_session
        self._question: tuple[int, str] | None = None
        self._heard_audio = False

    @property
    def _busy(self) -> bool:
        return self._unflushed or self._pending > 0

    def can_generate_metrics(self) -> bool:
        return True

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self._open()
        self._pinger = self.create_task(self._ping())

    async def stop(self, frame: EndFrame):
        await super().stop(frame)
        await self._shutdown()

    async def cancel(self, frame: CancelFrame):
        await super().cancel(frame)
        await self._shutdown()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMFullResponseEndFrame):
            await self.flush_audio()

    async def run_tts(self, text: str) -> AsyncGenerator[Frame | None, None]:
        if self._ws is None or self._ws.state is not State.OPEN:
            await self._close()
            if not await self._open():
                return
        if not self._busy:
            await self.start_ttfb_metrics()
            yield TTSStartedFrame()
        if self._session:
            talk = self._session.talk
            # A flush separates the lead from the exact, app-authored question. Bulbul
            # sends one final per flush. Never infer identity from a medicine substring.
            for item in talk.agenda or ():
                if item.dose and item.key == talk.pending and text.strip() == item.lines[0]:
                    await self.flush_audio()
                    self._question = (self._pending, item.key)
                    break
        self._unflushed = True
        await _send_json(self._ws, {"type": "text", "data": {"text": text}})
        await self.start_tts_usage_metrics(text)
        yield None

    async def flush_audio(self):
        if self._unflushed:
            self._unflushed = False
            self._pending += 1
            await _send_json(self._ws, {"type": "flush"})

    async def _handle_interruption(self, frame: InterruptionFrame, direction: FrameDirection):
        await super()._handle_interruption(frame, direction)
        # Reconnecting is how audio still being synthesised gets dropped.
        if self._busy:
            await self._close()
            await self._open()

    async def _open(self) -> bool:
        config = {
            "speaker": self._voice_id,
            "language_code": self._language_code,
            "speech_sample_rate": self.sample_rate,
            "output_audio_codec": "linear16",
            "min_buffer_size": 30,
        }
        for attempt in range(1, MAX_RECONNECTS + 1):
            try:
                self._ws = await connect(
                    self._url, additional_headers={AUTH_HEADER: self._api_key}, open_timeout=10
                )
                await _send_json(self._ws, {"type": "config", "data": config})
                self._reader = self.create_task(self._read(self._ws))
                return True
            except Exception as e:
                logger.warning(f"[TTS] Connection failed ({type(e).__name__}).")
                if _rejected_key(e) or attempt == MAX_RECONNECTS:
                    break
                await asyncio.sleep(RECONNECT_DELAY * attempt)
        self._ws = None
        await self.push_error("Text to speech unavailable.", fatal=True)
        return False

    async def _read(self, ws: ClientConnection) -> None:
        try:
            async for raw in ws:
                await self._on_message(json.loads(raw))
        except ConnectionClosed:
            pass
        except Exception as e:
            logger.warning(f"[TTS] Reading failed ({type(e).__name__}).")
        # This socket is finished, so the next sentence opens a new one.
        self._ws = None
        if self._busy:
            self._forget()  # what was not synthesised was not heard out
            await self.push_frame(TTSStoppedFrame())
        await ws.close()

    async def _on_message(self, message: dict) -> None:
        kind, data = message.get("type"), message.get("data") or {}
        if kind == "audio" and self._busy:
            self._heard_audio = True
            await self.stop_ttfb_metrics()
            audio = base64.b64decode(data["audio"])
            if audio and self._question and self._question[0] == 0:
                # The transport retains a partial PCM chunk across data frames.
                # Drain any lead samples before the marker. At most one chunk of
                # silence remains, so only question sound can open eligibility.
                padding = bytes(2 * (self.sample_rate // 100) * OUTPUT_BLOCKS)
                await self.push_frame(TTSAudioRawFrame(padding, self.sample_rate, 1))
                await self.push_frame(QuestionAudio(self._question[1]))
                self._question = None
            await self.push_frame(TTSAudioRawFrame(audio, self.sample_rate, 1))
        elif kind == "event" and data.get("event_type") == "final":
            if self._question:
                ahead, key = self._question
                self._question = (ahead - 1, key) if ahead else None
            self._pending = max(0, self._pending - 1)
            if not self._busy:
                await self.push_frame(TTSStoppedFrame())
        elif kind == "error":
            code = data.get("code")
            if self._session:
                self._session.talk.failed_question = self._session.talk.pending
                self._session.talk.audible = None
            # Settings rejected before any audio means the call would stay mute.
            fatal = code in (400, 422) and not self._heard_audio
            await self.push_error(f"Text to speech error {code}.", fatal=fatal)

    async def _ping(self) -> None:
        while True:
            await asyncio.sleep(self.PING_SECONDS)
            await _send_json(self._ws, {"type": "ping"})

    def _forget(self) -> None:
        self._question = None
        self._unflushed, self._pending = False, 0

    async def _close(self) -> None:
        self._forget()
        if self._reader:
            await self.cancel_task(self._reader)
            self._reader = None
        if self._ws:
            await self._ws.close()
            self._ws = None

    async def _shutdown(self) -> None:
        if self._pinger:
            await self.cancel_task(self._pinger)
            self._pinger = None
        await self._close()


class EmptyReply(Exception):
    """The model sent back neither words nor a tool call."""


class SarvamLLMService(SpokenTextTracker, OpenAILLMService):
    """Sarvam 105B on the OpenAI compatible v2 chat endpoint."""

    records_speech = False  # the spoken guard does, further down the pipeline

    def __init__(
        self, *, api_key: str, model: str, base_url: str, session: CallSession, **kwargs
    ):
        self.session = session
        self._failures = 0
        self._given_up = False
        self._used_tools = False  # in the current turn
        # sarvam-105b thinks before speaking unless told not to; the conversations model never does.
        # Sarvam authenticates with its own header, so the bearer header is left out.
        extra: dict = {"extra_headers": {"Authorization": Omit()}}
        if model == "sarvam-105b":
            extra["reasoning_effort"] = "none"
        super().__init__(
            model=model,
            base_url=base_url,
            params=OpenAILLMService.InputParams(max_tokens=300, extra=extra),
            default_headers={AUTH_HEADER: api_key, "x-session-affinity": str(uuid.uuid4())},
            **kwargs,
        )

    def create_client(self, base_url=None, default_headers=None, **kwargs):
        # The client insists on a key; the placeholder is never sent (see extra_headers).
        return AsyncOpenAI(
            api_key="unused",
            base_url=base_url,
            default_headers=default_headers,
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=0,  # a silent retry would double the wait
        )

    async def run_function_calls(self, function_calls):
        self._used_tools = True
        self.session.tools_called |= {c.function_name: c.arguments or {} for c in function_calls}
        for call in function_calls:
            if call.function_name == "report_health_metric":
                told = call.arguments or {}
                self.session.talk.noted(told.get("metric_type"), told.get("status"))
        if any(c.function_name == "report_emergency" for c in function_calls):
            # Said at once, by our line: the model is not asked again.
            self.session.talk.reported_emergency = True
            self.session.talk.emergency = True
            self.session.talk.close(len(turns(self.session.transcript)))
            self.session.fixed_reply = True
        if any(c.function_name == "report_health_metric" and (c.arguments or {}).get("metric_type") == "meds"
               for c in function_calls):
            self.session.talk.medicine_metric = True
            # The model has filed a medicine, so one came up: the door closes on this reply.
            self.session.talk.close(len(turns(self.session.transcript)))
            self.session.fixed_reply = True
        # end_call is left out: it waits for speech, so nothing may wait for it.
        self.session.open_tools = sum(
            c.function_name != "end_call" and self.has_function(c.function_name)
            for c in function_calls
        )
        self.session.reply_due = False
        await super().run_function_calls(function_calls)

    async def _process_context(self, context):
        if self._given_up:
            return
        try:
            await self._answer(context)
        except (AuthenticationError, PermissionDeniedError, NotFoundError) as e:
            await self.push_error(f"Language model unavailable ({type(e).__name__}).", fatal=True)
        except Exception as e:  # anything else would leave the parent listening to silence
            await self._cover_for_failure(e)
        else:
            self._failures = 0

    async def _answer(self, context) -> None:
        """Now and then a goodbye gets an empty reply. Asked once more, the model nearly always
        answers, and an empty one takes it only a third of a second."""
        for _ in range(2):
            self._used_tools = False
            await super()._process_context(context)
            if self._used_tools or self.turn_text.strip():
                return
        raise EmptyReply

    async def _cover_for_failure(self, error: Exception) -> None:
        self._failures += 1
        logger.warning(f"[LLM] No reply ({type(error).__name__}), {self._failures} in a row.")
        lines = spoken.for_parent(self.session.parent_context)
        if self.session.talk.emergency:
            await self.push_frame(HouseLine(f" {lines.emergency}"))
            return
        if self._failures < MAX_LLM_FAILURES:
            await self.push_frame(HouseLine(f" {lines.retry}"))
            return
        self._given_up = True
        self.session.assistant_failed = True
        await self.push_frame(HouseLine(f" {lines.line_trouble} {lines.goodbye}"))
        # Not awaited here: the goodbye is only spoken once this method has returned.
        self.create_task(self._hang_up_after_goodbye())

    async def _hang_up_after_goodbye(self) -> None:
        await self.session.speech.wait_until_finished(start_grace=5.0)
        await self.session.hang_up()
        await self.session.stop()
