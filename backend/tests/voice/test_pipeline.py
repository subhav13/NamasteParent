"""The real Sarvam pipeline, run against local fake services."""

import asyncio
import base64
import subprocess
import sys
from pathlib import Path

import pytest
from fakes import REPLY_AUDIO, FakeTransport, text_reply, tool_reply, until

from app.voice.prompts import build_greeting
from app.voice.sarvam_bot import build_sarvam_pipeline, transport_params
from app.voice.sarvam_services import BulbulTTSService, SaarasRealtimeSTTService, SarvamLLMService
from app.voice.session import CallSession
from config import settings

BACKEND = Path(__file__).parents[2]
LOUD, QUIET = b"\x10\x27", b"\x00\x00"
CONTEXT = {"id": "parent-1", "name": "Sunita", "child_name": "Ravi", "timezone": "UTC"}


class Harness:
    def __init__(self):
        self.session = CallSession("call-1", "log-1", dict(CONTEXT))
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


def test_vad_stop_is_700ms():
    assert transport_params().vad_analyzer.params.stop_secs == 0.7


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
        for n in ("report_health_metric", "schedule_busy_callback", "end_call")
    )
    queued = []

    async def queue_frame(frame):
        queued.append(type(frame).__name__)

    monkeypatch.setattr(voice.task, "queue_frame", queue_frame)
    await voice.greet()
    assert queued == ["LLMRunFrame"]


def test_openai_resources_are_imported_before_any_call():
    # conftest gives the child the same offline setup as this process.
    code = (
        "import sys; sys.path.insert(0, 'tests');"
        "import conftest, app.voice.sarvam_services;"
        "sys.exit('openai.resources.chat.completions' not in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code], cwd=BACKEND).returncode == 0
