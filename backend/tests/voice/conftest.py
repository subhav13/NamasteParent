import os

for _key, _value in {
    "CRON_SECRET": "x",
}.items():
    os.environ.setdefault(_key, _value)

import sys  # noqa: E402
import types  # noqa: E402

import pytest  # noqa: E402
from fakes import FakeSarvam  # noqa: E402

from app import database  # noqa: E402
from app.services import speech  # noqa: E402
from app.voice import agent, hangup, sarvam_services  # noqa: E402
from config import settings  # noqa: E402


@pytest.fixture(autouse=True)
def voice_settings(monkeypatch):
    for name, value in {
        "VOICE_PROVIDER": "sarvam",
        "SARVAM_API_KEY": "test-sarvam-key",
        "GEMINI_API_KEY": None,
        "SARVAM_LLM_MODEL": "sarvam-105b-conversations",
        "SARVAM_STT_MODEL": "saaras:v4",
        "SARVAM_STT_MODE": "codemix",
        "SARVAM_LANGUAGE": "hi-IN",
        "SARVAM_TTS_MODEL": "bulbul:v4-flash",
        "SARVAM_TTS_VOICE": "ishita_enhi_companion",
        "AGENT_ID": "agent-under-test",
        "AGENT_TOKEN": "test-agent-token",
        "EXPECTED_AGENT_ID": None,
        "AGENT_DEBUG": False,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(agent, "GREETING_DELAY_SECONDS", 0)


@pytest.fixture(autouse=True)
def hangups(monkeypatch):
    """Records REST hangups instead of calling the provider."""
    calls = []

    class FakeVoice:
        def hangup(self, **kwargs):
            calls.append(kwargs)

    class FakeRestClient:
        def __init__(self, token):
            self.voice = FakeVoice()

    monkeypatch.setattr(hangup, "RestClient", FakeRestClient)
    return calls


@pytest.fixture
async def sarvam(monkeypatch):
    server = FakeSarvam()
    await server.start()
    monkeypatch.setattr(sarvam_services, "STT_URL", server.stt_url)
    monkeypatch.setattr(sarvam_services, "TTS_URL", server.tts_url)
    monkeypatch.setattr(speech, "TTS_URL", server.tts_url)
    monkeypatch.setattr(sarvam_services, "RECONNECT_DELAY", 0.01)
    monkeypatch.setattr(settings, "SARVAM_LLM_BASE_URL", server.llm_url)
    monkeypatch.setattr(settings, "SARVAM_DECISIONS_URL", server.decision_url)
    yield server
    await server.stop()
    assert not server.refused, f"Sarvam would have refused: {server.refused}"


@pytest.fixture
def db(monkeypatch):
    """An in-memory stand-in for the database functions the voice layer uses."""
    state = types.SimpleNamespace(
        log={"status": "pending", "parent_id": "parent-1"},
        updates=[],
        context={"id": "parent-1", "name": "Sunita", "child_name": "Ravi", "timezone": "UTC"},
        context_error=None,
        calls_today=[],
    )

    async def get_call_log(call_id):
        return state.log

    async def update_call_log(call_id, updates):
        state.updates.append((call_id, updates))

    async def get_parent_context(parent_id):
        if state.context_error:
            raise state.context_error
        return state.context

    async def get_parent_memory(parent_id):
        return {"rolling_short_term_context": "Knee was sore yesterday."}

    async def get_today_metrics(parent_id, timezone_str="UTC"):
        return None

    async def get_calls_since(parent_id, since_iso):
        return state.calls_today

    for function in (
        get_call_log,
        update_call_log,
        get_parent_context,
        get_parent_memory,
        get_today_metrics,
        get_calls_since,
    ):
        monkeypatch.setattr(database, function.__name__, function)
    return state


@pytest.fixture
def post_call(monkeypatch):
    fake = types.ModuleType("app.services.post_call")
    fake.finalized, fake.aborted = [], []

    async def finalize_call(call_id, parent_context, transcript, **kwargs):
        fake.finalized.append({"call_id": call_id, "transcript": transcript, **kwargs})

    async def abort_call(call_id, parent_id, reason):
        fake.aborted.append((call_id, parent_id, reason))

    fake.finalize_call, fake.abort_call = finalize_call, abort_call
    monkeypatch.setitem(sys.modules, "app.services.post_call", fake)
    return fake
