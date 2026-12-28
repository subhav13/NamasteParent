"""The real Sarvam pipeline, run against local fake services."""

import asyncio
import base64
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fakes import HOLD, REPLY_AUDIO, FakeTransport, text_reply, tool_reply, until

from app import languages
from app.voice import sarvam_services
from app.voice import spoken as wording
from app.voice.prompts import build_greeting
from app.voice.sarvam_bot import build_sarvam_pipeline, speech_settings, transport_params
from app.voice.sarvam_services import (
    BulbulTTSService,
    SaarasRealtimeSTTService,
    SarvamLLMService,
)
from app.voice.session import CallSession
from config import settings

BACKEND = Path(__file__).parents[2]
LOUD, QUIET = b"\x10\x27", b"\x00\x00"
CONTEXT = {"id": "parent-1", "name": "Sunita", "child_name": "Ravi", "timezone": "UTC"}
HINDI = wording.SPOKEN["hi-IN"]


class Harness:
    def __init__(self, context: dict = CONTEXT):
        self.session = CallSession("call-1", "log-1", dict(context))
        self.transport = FakeTransport()
        self.voice = build_sarvam_pipeline(self.session, self.transport)
        self.session.stop = self.voice.stop
        self.hung_up = 0

        async def hang_up():
            self.hung_up += 1

        self.session.hang_up = hang_up

    async def __aenter__(self):
        self.runner = asyncio.create_task(self.voice.run())
        await until(lambda: self.transport.input().ready)
        return self

    async def __aexit__(self, *exc):
        await self.voice.stop()
        await asyncio.wait_for(self.runner, 10)

    async def say(self):
        """The parent speaks for 600 ms and then pauses long enough to end the turn."""
        await self.transport.input().feed(QUIET, 600)
        await self.transport.input().feed(LOUD, 600)
        await self.transport.input().feed(QUIET, 1000)


def events(server, kind="event"):
    return [m[kind] for m in server.stt_messages]


def test_the_voice_detector_does_not_phone_home():
    code = (
        "import sys, os, app.voice; "
        "assert 'onnxruntime' not in sys.modules, 'loaded before telemetry was switched off'; "
        "print(os.environ['ORT_DISABLE_TELEMETRY'])"
    )
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    run = subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True
    )
    assert run.returncode == 0 and run.stdout.strip().endswith("1"), run.stderr[-500:]


def test_voice_detection_settings():
    sarvam_vad = transport_params("sarvam").vad_analyzer.params
    assert (sarvam_vad.stop_secs, sarvam_vad.min_volume) == (0.7, 0.12)
    gemini_vad = transport_params("gemini_live").vad_analyzer.params
    assert gemini_vad.stop_secs == 0.7 and gemini_vad.min_volume > 0.12


async def test_pipeline_order_and_models(sarvam):
    harness = Harness()
    processors = harness.voice.task._pipeline.processors[1].processors
    services = [
        p
        for p in processors
        if isinstance(p, (SaarasRealtimeSTTService, SarvamLLMService, BulbulTTSService))
    ]
    assert [type(s) for s in services] == [
        SaarasRealtimeSTTService,
        SarvamLLMService,
        BulbulTTSService,
    ]
    assert [s.model_name for s in services] == [
        "saaras:v4",
        "sarvam-105b-conversations",
        "bulbul:v4-flash",
    ]


async def test_audio_in_to_audio_out(sarvam):
    reply = "बहुत अच्छा। नींद कैसी रही?"
    sarvam.llm_replies = [text_reply(reply)]
    async with Harness() as harness:
        await harness.say()
        await until(lambda: any(m.startswith("Assistant:") for m in harness.session.transcript))
        await until(lambda: harness.transport.output().audio.startswith(REPLY_AUDIO[:1920]))

        stt = sarvam.stt_connections[0]
        assert stt["query"] == {
            "model": "saaras:v4",
            "language_code": "hi-IN",
            "mode": "codemix",
            "stream_type": "fast",
            "endpointing": "manual",
            "encoding": "linear16",
            "sample_rate": "16000",
        }
        assert stt["headers"]["api-subscription-key"] == "test-sarvam-key"

        # Onset: speech_start comes first, then audio that includes the 200 ms Silero-style
        # confirmation window that passed before the turn was detected.
        kinds = [m["event"] for m in sarvam.stt_messages]
        assert kinds[0] == "speech_start"
        assert kinds.index("speech_end") > 1
        sent = b"".join(
            base64.b64decode(m["audio"]) for m in sarvam.stt_messages if m["event"] == "audio_input"
        )
        loud_bytes = 600 * 32
        assert sum(sent[i : i + 2] == LOUD for i in range(0, len(sent), 2)) * 2 == loud_bytes

        tts = sarvam.tts_connections[0]
        assert tts["query"] == {"model": "bulbul:v4-flash", "send_completion_event": "true"}
        assert tts["headers"]["api-subscription-key"] == "test-sarvam-key"
        assert sarvam.tts_messages[0] == {
            "type": "config",
            "data": {
                "speaker": "ishita_enhi_companion",
                "language_code": "hi-IN",
                "speech_sample_rate": 24000,
                "output_audio_codec": "linear16",
                "min_buffer_size": 30,
            },
        }
        await until(lambda: {"type": "flush"} in sarvam.tts_messages)
        spoken = "".join(m["data"]["text"] for m in sarvam.tts_messages if m["type"] == "text")
        assert spoken.replace(" ", "") == reply.replace(" ", "")

        request = sarvam.llm_requests[0]
        assert request["headers"]["api-subscription-key"] == "test-sarvam-key"
        assert "Authorization" not in request["headers"]
        assert len(request["headers"]["x-session-affinity"]) == 36
        body = request["body"]
        assert body["model"] == "sarvam-105b-conversations"
        assert body["max_tokens"] == 300 and body["stream"] is True
        assert "reasoning_effort" not in body
        assert {t["function"]["name"] for t in body["tools"]} == {
            "report_health_metric",
            "schedule_busy_callback",
            "report_emergency",
            "end_call",
        }
        assert body["messages"][-1] == {"role": "user", "content": sarvam.transcript}
        assert harness.session.transcript == [
            f"User: {sarvam.transcript}",
            f"Assistant: {reply}",
        ]
    await until(lambda: "end" in [m["event"] for m in sarvam.stt_messages])


async def test_tool_call_round_trip(sarvam, monkeypatch):
    monkeypatch.setattr(settings, "SARVAM_LLM_MODEL", "sarvam-105b")
    arguments = {"metric_type": "breakfast", "status": "confirmed", "details": "poha"}
    sarvam.llm_replies = [tool_reply("report_health_metric", arguments), text_reply("बढ़िया जी।")]
    async with Harness() as harness:
        await harness.say()
        await until(lambda: len(sarvam.llm_requests) == 2)
        assert harness.session.accepted_metrics == {
            "breakfast": {"status": "confirmed", "details": "poha"}
        }
        assert sarvam.llm_requests[0]["body"]["reasoning_effort"] == "none"
        result = sarvam.llm_requests[1]["body"]["messages"][-1]
        assert result["role"] == "tool" and result["tool_call_id"] == "call_1"
        assert '"recorded": true' in result["content"]


def calls_in_one_turn(*calls: tuple[str, dict]) -> list[dict]:
    chunks = []
    for index, (name, arguments) in enumerate(calls):
        [chunk] = tool_reply(name, arguments)
        chunk["tool_calls"][0] |= {"index": index, "id": f"call_{index + 1}"}
        chunks.append(chunk)
    return chunks


def metric(name: str) -> tuple[str, dict]:
    return "report_health_metric", {"metric_type": name, "status": "confirmed"}


@pytest.mark.parametrize(
    "calls",
    [
        [metric("sleep"), metric("breakfast")],
        [metric("sleep"), ("end_call", {"reason": "done"})],
        [("end_call", {"reason": "done"}), metric("sleep")],
    ],
    ids=["two answers", "answer then hang up", "hang up then answer"],
)
async def test_one_reply_however_many_tools_a_turn_used(sarvam, calls):
    sarvam.llm_replies = [calls_in_one_turn(*calls), text_reply("बढ़िया जी।"), text_reply("फिर से।")]
    async with Harness() as harness:
        harness.session.last_assistant_text = "नाश्ता किया?"  # so hanging up is refused
        await harness.say()
        await until(lambda: len(sarvam.llm_requests) >= 2)
        await asyncio.sleep(0.5)
        assert len(sarvam.llm_requests) == 2
        assert "sleep" in harness.session.accepted_metrics and harness.hung_up == 0
        if calls[-1][0] != "end_call":  # the reply is made knowing every answer was recorded
            told = [m for m in sarvam.llm_requests[1]["body"]["messages"] if m["role"] == "tool"]
            assert '"recorded": true' in told[-1]["content"]


async def test_a_refused_callback_is_voiced_whatever_else_the_turn_recorded(sarvam):
    callback = ("schedule_busy_callback", {"delay_minutes": 30, "reason": "busy"})
    promise = text_reply("ठीक है, बाद में call करूँगी।")
    sarvam.llm_replies = [
        promise + calls_in_one_turn(callback, metric("sleep")),
        text_reply("कल बात करेंगे।"),
    ]
    async with Harness() as harness:
        harness.session.rescheduled_earlier_today = True
        await harness.say()
        await until(lambda: len(sarvam.llm_requests) == 2)
        assert "sleep" in harness.session.accepted_metrics


async def test_greeting_is_spoken_and_recorded(sarvam):
    async with Harness() as harness:
        await harness.voice.greet()
        await until(lambda: harness.transport.output().audio.startswith(REPLY_AUDIO[:1920]))
        assert {"type": "flush"} in sarvam.tts_messages

        # The greeting is recorded once, in the transcript and in what the model is told.
        await harness.say()
        await until(lambda: len(harness.session.transcript) == 3)
        greeting = build_greeting(CONTEXT)
        assert harness.session.transcript[:2] == [
            f"Assistant: {greeting}",
            f"User: {sarvam.transcript}",
        ]
        messages = sarvam.llm_requests[0]["body"]["messages"]
        assert [m["role"] for m in messages] == ["system", "assistant", "user"]
        assert messages[1]["content"] == greeting


async def test_interruption_drops_unfinished_speech(sarvam):
    sarvam.tts_completes = False
    async with Harness() as harness:
        await harness.voice.greet()
        await until(lambda: len(sarvam.tts_messages) >= 3)
        await harness.say()
        await until(lambda: len(sarvam.tts_connections) == 2)
        assert sarvam.tts_connections[0]["ws"].closed


async def test_end_call_waits_for_goodbye_then_hangs_up(sarvam):
    sarvam.llm_replies = [
        text_reply("ठीक है, अपना ध्यान रखिए।") + tool_reply("end_call", {"reason": "done"})
    ]
    async with Harness() as harness:
        await harness.say()
        await until(lambda: harness.hung_up == 1)
        assert harness.transport.output().audio.startswith(REPLY_AUDIO[:1920])
        await asyncio.wait_for(harness.runner, 10)
    assert len(sarvam.llm_requests) == 1


async def test_the_parent_hears_a_goodbye_when_the_model_hangs_up_silently(sarvam):
    sarvam.llm_replies = [tool_reply("end_call", {"reason": "done"})]
    async with Harness() as harness:
        await harness.say()
        await until(lambda: harness.hung_up == 1)
        assert harness.session.transcript[-1] == f"Assistant: {HINDI.goodbye}"
        assert harness.transport.output().audio.startswith(REPLY_AUDIO[:1920])
    assert len(sarvam.llm_requests) == 1


@pytest.mark.parametrize("empty,said", [(1, "ठीक है जी।"), (2, HINDI.retry)])
async def test_an_empty_reply_is_asked_for_again_and_never_met_with_silence(sarvam, empty, said):
    sarvam.llm_replies = [[] for _ in range(empty)] + [text_reply("ठीक है जी।")]
    async with Harness() as harness:
        await harness.say()
        await until(lambda: harness.session.transcript[-1] == f"Assistant: {said}")
        assert harness.hung_up == 0
    assert len(sarvam.llm_requests) == 2


async def test_a_goodbye_that_answers_a_question_is_not_met_with_silence(sarvam):
    """Refused once because of its own question, the model tries to hang up again, and again."""
    sarvam.llm_replies = [tool_reply("end_call", {"reason": "done"}) for _ in range(6)]
    async with Harness() as harness:
        harness.session.last_assistant_text = "नाश्ता किया?"
        await harness.say()
        await until(lambda: harness.hung_up == 1)
        assert harness.session.transcript[-1] == f"Assistant: {HINDI.goodbye}"
    assert len(sarvam.llm_requests) == 2


@pytest.mark.parametrize("answer_first", [True, False])
async def test_an_answer_recorded_while_hanging_up_is_replied_to_once(sarvam, answer_first):
    calls = [metric("sleep"), ("end_call", {"reason": "done"})]
    goodbye = "अच्छा जी, फिर बात करेंगे।"
    sarvam.llm_replies = [
        calls_in_one_turn(*(calls if answer_first else calls[::-1])),
        text_reply(goodbye),
    ]
    async with Harness() as harness:
        await harness.say()
        await until(lambda: harness.hung_up == 1)
        said = [line for line in harness.session.transcript if line.startswith("Assistant")]
        assert said == [f"Assistant: {goodbye}"]
    assert len(sarvam.llm_requests) == 2


async def test_voicemail_hangs_up_without_asking_the_model(sarvam):
    sarvam.transcript = "The person you are trying to reach is not available."
    async with Harness() as harness:
        await harness.say()
        await until(lambda: harness.hung_up == 1)
        await asyncio.wait_for(harness.runner, 10)
    assert harness.session.voicemail
    assert sarvam.llm_requests == []


@pytest.mark.parametrize(
    "error",
    [
        ({"event": "error", "code": "invalid_subscription_key", "is_fatal": True}, 1003),
        (None, 4000),
    ],
    ids=["bad-key-event", "close-4000"],
)
async def test_fatal_stt_error_ends_the_call_without_retrying(sarvam, error):
    sarvam.stt_error = error
    harness = Harness()
    await asyncio.wait_for(harness.voice.run(), 10)
    assert len(sarvam.stt_connections) == 1


async def test_stt_reconnects_after_a_server_error_then_gives_up(sarvam):
    sarvam.stt_error = (None, 1011)
    harness = Harness()
    await asyncio.wait_for(harness.voice.run(), 10)
    assert len(sarvam.stt_connections) == 4


@pytest.mark.parametrize(
    "message", ['{"event": "session.end"}', "not json"], ids=["session-end", "unreadable"]
)
async def test_stt_replaces_a_dead_connection_and_keeps_hearing(sarvam, message):
    sarvam.stt_after_first_turn = message
    async with Harness() as harness:
        await harness.say()
        await until(lambda: len(sarvam.stt_connections) == 2 and len(sarvam.llm_requests) == 1)
        await until(lambda: sarvam.stt_connections[0]["ws"].closed)
        await harness.say()
        await until(lambda: len(sarvam.llm_requests) == 2)


async def test_stt_sessions_that_keep_ending_end_the_call(sarvam):
    sarvam.stt_ends_every_session = True
    harness = Harness()
    await asyncio.wait_for(harness.voice.run(), 10)
    assert len(sarvam.stt_connections) == 4


async def test_tts_drops_an_unreadable_socket_and_speaks_on_a_new_one(sarvam):
    sarvam.tts_first_reply = "not json"
    async with Harness() as harness:
        await harness.voice.greet()
        await until(lambda: sarvam.tts_connections and sarvam.tts_connections[0]["ws"].closed)
        assert not harness.transport.output().audio
        await harness.voice.greet()
        await until(lambda: harness.transport.output().audio.startswith(REPLY_AUDIO[:1920]))
        assert len(sarvam.tts_connections) == 2


async def test_gemini_fallback_builds_with_the_same_tools_and_greets(monkeypatch):
    from app.voice.gemini_live_bot import GeminiLiveService, build_gemini_pipeline

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")
    session = CallSession("call-1", "log-1", dict(CONTEXT))
    voice = build_gemini_pipeline(session, FakeTransport())
    processors = voice.task._pipeline.processors[1].processors
    llm = next(p for p in processors if isinstance(p, GeminiLiveService))
    assert all(
        llm.has_function(n)
        for n in ("report_health_metric", "schedule_busy_callback", "report_emergency", "end_call")
    )
    queued = []

    async def queue_frame(frame):
        queued.append(type(frame).__name__)

    monkeypatch.setattr(voice.task, "queue_frame", queue_frame)
    await voice.greet()
    assert queued == ["LLMRunFrame"]

    # Gemini emits its own sound. Its assistant transcript and tool cannot create agenda replies.
    from app.schemas import HealthReport
    from app.services import call_plan, summarize
    from app.voice import bounded

    session.add_line("Assistant", "Did you take your tablet?")
    await session.on_user_text("Yes, I took it.")
    session.accepted_metrics["meds"] = {"status": "confirmed"}
    claim = HealthReport(medicines_taken=["Iron"], medicine_status="taken",
                         medicine_answers=[{"name": "Iron", "dose": "breakfast", "answer": "took it"}])
    note = call_plan.settle(summarize.apply_accepted_metrics(claim, session.accepted_metrics),
                            bounded.local_now(CONTEXT), CONTEXT, responded=session.talk.responded)
    assert not session.talk.responded
    assert note.medicine_status == "unknown" and note.medicines_taken == []
    assert all(a.answer != "took it" for a in note.medicine_answers)


def test_openai_resources_are_imported_before_any_call():
    # conftest gives the child the same offline setup as this process.
    code = (
        "import sys; sys.path.insert(0, 'tests');"
        "import conftest, app.voice.sarvam_services;"
        "sys.exit('openai.resources.chat.completions' not in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code], cwd=BACKEND).returncode == 0


# --- noise must not silence the assistant -----------------------------------

TWO_SECONDS = b"\x11\x01" * 48000  # at 24 kHz


async def _noise(harness):
    """Sound with no words in it: the speech service returns an empty transcript."""
    await harness.transport.input().feed(LOUD, 400)
    await harness.transport.input().feed(QUIET, 1000)


async def test_noise_does_not_cut_off_a_reply(sarvam):
    sarvam.reply_audio = TWO_SECONDS
    async with Harness() as harness:
        await harness.voice.greet()
        await until(lambda: len(harness.transport.output().audio) > 9600)
        sarvam.transcript = ""
        await _noise(harness)
        await until(lambda: len(harness.transport.output().audio) >= len(TWO_SECONDS))
        assert len(sarvam.tts_connections) == 1  # nothing was thrown away
        assert sarvam.llm_requests == []


async def test_noise_during_goodbye_still_hangs_up(sarvam):
    sarvam.reply_audio = TWO_SECONDS
    sarvam.llm_replies = [
        text_reply("ठीक है, अपना ध्यान रखिए।") + tool_reply("end_call", {"reason": "done"})
    ]
    async with Harness() as harness:
        await harness.say()
        await until(lambda: len(harness.transport.output().audio) > 9600)
        sarvam.transcript = ""
        await _noise(harness)
        await until(lambda: harness.hung_up == 1)


# --- a failing model must not leave silence ---------------------------------


def spoken(sarvam) -> str:
    """What Bulbul was asked to say: one message per sentence."""
    return " ".join(m["data"]["text"] for m in sarvam.tts_messages if m["type"] == "text")


async def test_one_model_failure_is_covered_and_the_call_goes_on(sarvam):
    sarvam.llm_errors = [500, None, 500]
    async with Harness() as harness:
        for turn in range(1, 4):
            await harness.say()
            await until(lambda: len(harness.session.transcript) == turn * 2)
        assert harness.session.transcript[1] == f"Assistant: {HINDI.retry}"
        # A reply in between starts the count again, so the second failure is forgiven too.
        assert harness.session.transcript[5] == f"Assistant: {HINDI.retry}"
        assert HINDI.retry in spoken(sarvam)
        assert len(sarvam.llm_requests) == 3  # no silent retries while the parent waits
        assert harness.hung_up == 0 and not harness.session.assistant_failed


async def test_repeated_model_failures_end_the_call(sarvam):
    sarvam.llm_errors = [503, 503]
    async with Harness() as harness:
        await harness.say()
        await until(lambda: len(harness.session.transcript) == 2)
        await harness.say()
        await until(lambda: harness.runner.done())
        assert harness.hung_up == 1 and harness.session.assistant_failed
        assert HINDI.line_trouble in spoken(sarvam) and HINDI.goodbye in spoken(sarvam)
        farewell = f"Assistant: {HINDI.line_trouble} {HINDI.goodbye}"
        assert harness.session.transcript[-1] == farewell


async def test_a_slow_model_is_given_up_on(sarvam, monkeypatch):
    monkeypatch.setattr(sarvam_services, "LLM_TIMEOUT_SECONDS", 0.2)
    sarvam.llm_delay = 1.0
    async with Harness() as harness:
        await harness.say()
        await until(lambda: HINDI.retry in spoken(sarvam), timeout=5)


# --- a call in each language ---------------------------------------------

# A first sentence and the rest of the reply, each with the punctuation that language writes.
REPLIES = {
    "hi-IN": ("बहुत अच्छा।", "नींद कैसी रही आपकी?"),
    "bn-IN": ("খুব ভালো।", "ঘুম কেমন হল আপনার?"),
    "ta-IN": ("மிகவும் நல்லது.", "தூக்கம் எப்படி இருந்தது?"),
    "te-IN": ("చాలా మంచిది.", "నిద్ర ఎలా పట్టింది మీకు?"),
    "mr-IN": ("खूप छान.", "झोप कशी झाली तुमची?"),
    "gu-IN": ("ખૂબ સરસ.", "ઊંઘ કેવી આવી તમને?"),
    "kn-IN": ("ತುಂಬಾ ಒಳ್ಳೆಯದು.", "ನಿದ್ದೆ ಹೇಗಿತ್ತು ನಿಮಗೆ?"),
    "ml-IN": ("വളരെ നല്ലത്.", "ഉറക്കം എങ്ങനെ ഉണ്ടായിരുന്നു?"),
    "pa-IN": ("ਬਹੁਤ ਵਧੀਆ।", "ਨੀਂਦ ਕਿਵੇਂ ਆਈ ਤੁਹਾਨੂੰ?"),
    "od-IN": ("ବହୁତ ଭଲ।", "ନିଦ କେମିତି ହେଲା ଆପଣଙ୍କର?"),
}
# An everyday thing for the parent to say in each language, so that the model may answer.
HEARD = {
    "hi-IN": "मैं ठीक हूँ", "bn-IN": "আমি ভালো আছি", "ta-IN": "நான் நல்லா இருக்கேன்",
    "te-IN": "నేను బాగున్నాను", "mr-IN": "मी छान आहे", "gu-IN": "હું મજામાં છું",
    "kn-IN": "ನಾನು ಚೆನ್ನಾಗಿದ್ದೀನಿ", "ml-IN": "എനിക്ക് സുഖമാണ്", "pa-IN": "ਮੈਂ ਠੀਕ ਹਾਂ", "od-IN": "ମୁଁ ଭଲ ଅଛି",
}


@pytest.mark.parametrize("code", list(languages.CALL_LANGUAGES))
async def test_a_call_in_each_language(sarvam, code):
    sarvam.transcript = HEARD[code]
    first, second = REPLIES[code]
    word, rest = second.split(" ", 1)
    sarvam.llm_replies = [[{"content": f"{first} {word}"}, HOLD, {"content": f" {rest}"}]]
    context = {**CONTEXT, "language": code, "allow_audio_recording": True}
    async with Harness(context) as harness:
        await harness.voice.greet()
        await until(lambda: harness.transport.output().audio.startswith(REPLY_AUDIO[:1920]))
        await harness.say()
        # The model has not finished, and its first sentence is already being spoken.
        await until(lambda: first in spoken(sarvam))
        assert rest not in spoken(sarvam)
        sarvam.released.set()
        await until(lambda: len(harness.session.transcript) == 3)
        assert harness.session.transcript == [
            f"Assistant: {build_greeting(context)}",
            f"User: {sarvam.transcript}",
            f"Assistant: {first} {second}",
        ]
        await until(lambda: rest in spoken(sarvam))

    heard = sarvam.stt_connections[0]["query"]["language_code"]
    assert heard == ("or-IN" if code == "od-IN" else code)  # realtime speech to text's Odia
    config = sarvam.tts_messages[0]["data"]
    assert config["language_code"] == code
    assert config["speaker"] == wording.SPOKEN[code].voice
    system = sarvam.llm_requests[0]["body"]["messages"][0]["content"]
    assert wording.SPOKEN[code].style in system and wording.SPOKEN[code].respect in system


@pytest.mark.parametrize("code", list(languages.CALL_LANGUAGES))
async def test_a_failing_model_is_covered_in_the_parents_language(sarvam, code):
    sarvam.llm_errors = [503, 503]
    async with Harness({**CONTEXT, "language": code}) as harness:
        await harness.say()
        await until(lambda: len(harness.session.transcript) == 2)
        await harness.say()
        await until(lambda: harness.runner.done())
    lines = wording.SPOKEN[code]
    assert harness.session.transcript[1] == f"Assistant: {lines.retry}"
    assert harness.session.transcript[-1] == f"Assistant: {lines.line_trouble} {lines.goodbye}"


@pytest.mark.parametrize(
    "server_language, parent_language, listens, speaks, voice",
    [
        ("hi-IN", None, "hi-IN", "hi-IN", "ishita_enhi_companion"),
        ("auto", None, "auto", "hi-IN", "ishita_enhi_companion"),
        ("ta-IN", None, "ta-IN", "ta-IN", "server-voice"),
        ("hi-IN", "ta-IN", "ta-IN", "ta-IN", "nila_ta_customer"),
        ("auto", "hi-IN", "hi-IN", "hi-IN", "ishita_enhi_companion"),
        ("ta-IN", "hi-IN", "hi-IN", "hi-IN", "ishita_enhi_companion"),
        ("ta-IN", "ta-IN", "ta-IN", "ta-IN", "server-voice"),
    ],
)
def test_which_language_and_voice_a_call_uses(
    monkeypatch, server_language, parent_language, listens, speaks, voice
):
    monkeypatch.setattr(settings, "SARVAM_LANGUAGE", server_language)
    # SARVAM_TTS_VOICE belongs to the server's language.
    if server_language == "ta-IN":
        monkeypatch.setattr(settings, "SARVAM_TTS_VOICE", "server-voice")
    assert speech_settings({"language": parent_language}) == (listens, speaks, voice)


async def test_gemini_has_no_agenda_identity_so_reasks_without_credit(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.schemas import HealthReport
    from app.services import call_plan, doses
    from app.services.metrics_service import medication_score
    from app.voice.gemini_live_bot import build_gemini_pipeline
    from app.voice.spoken_guard import SpokenGuard

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")
    zone = "Asia/Kolkata"
    reminders = [{"kind": "medicine", "title": name, "slots": ["after_breakfast"],
                  "starts_on": "2027-01-04", "ends_on": None} for name in ("Iron", "Telma")]
    calls, counts = [], []
    for day in (4, 5, 6):
        when = datetime(2027, 1, day, 10, 30, tzinfo=ZoneInfo(zone))
        earlier = doses.asked_before(calls, reminders, zone)
        parent = CONTEXT | {"timezone": zone, "reminders": reminders, "medicines_confirmed": True,
                            "doses_asked": earlier}
        session = CallSession("call", "log", parent)
        voice = build_gemini_pipeline(session, FakeTransport())
        assert not any(isinstance(p, SpokenGuard) for p in voice.task._pipeline.processors[1].processors)
        _, due = doses.to_call(reminders, when, earlier)
        counts.append(len(due))
        for dose in due:
            session.add_line("Assistant", f"Did you take {dose.name}?")
            await session.on_user_text("Yes")
        assert not session.talk.responded and not session.talk.agenda
        reader = HealthReport(medicine_status="taken", medicine_answers=[d.answer("took it") for d in due])
        report = call_plan.settle(reader, when, parent, responded=session.talk.responded)
        assert {a.answer for a in report.medicine_answers} == {"no answer"}
        assert not report.medicines_taken and medication_score(report) is None
        calls.append({"created_at": when.isoformat(), "extracted_data": report.model_dump(mode="json")})
    assert counts == [2, 4, 4]
