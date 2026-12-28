"""Call lifecycle: provider choice, session guards, finalisation and reconnects."""

import asyncio
from types import SimpleNamespace

import pytest
from fakes import FakeTransport, until

from app.voice import agent
from config import settings


class FakePipeline:
    """Runs until stopped, like a live call."""

    def __init__(self, session):
        self.session = session
        self.greetings = 0
        self.stopped = asyncio.Event()
        self.task = SimpleNamespace(event_handler=self._register)
        self.on_error = None

    def _register(self, name):
        def decorator(handler):
            self.on_error = handler
            return handler

        return decorator

    async def greet(self):
        self.greetings += 1

    async def run(self):
        await self.stopped.wait()

    async def stop(self):
        self.stopped.set()


@pytest.fixture
def pipelines(monkeypatch):
    built = []

    def build(session, transport):
        pipeline = FakePipeline(session)
        pipeline.transport = transport
        built.append(pipeline)
        return pipeline

    monkeypatch.setattr(agent, "TelecmiTransport", lambda params: FakeTransport())
    monkeypatch.setattr(agent, "transport_params", lambda provider: None)
    monkeypatch.setattr(agent, "build_sarvam_pipeline", build)
    return built


def start(metadata):
    return asyncio.create_task(
        agent.create_session("call-1", "agent", "from", "to", metadata=metadata)
    )


METADATA = {"parent_id": "parent-1", "log_id": "log-1"}


@pytest.mark.parametrize(
    "selected, allowed, sarvam_key, gemini_key, expected",
    [
        ("sarvam", False, "s", None, "sarvam"),
        ("sarvam", False, "s", "g", "sarvam"),
        ("sarvam", True, "s", "g", "sarvam"),
        # A missing Sarvam key never brings in a voice whose words cannot be checked.
        ("sarvam", False, None, "g", None),
        ("sarvam", True, None, "g", None),
        ("gemini_live", False, "s", "g", None),
        ("gemini_live", False, None, "g", None),
        ("gemini_live", True, None, "g", "gemini_live"),
        ("gemini_live", True, "s", "g", "gemini_live"),
        ("gemini_live", True, "s", None, "sarvam"),
        ("sarvam", False, None, None, None),
        ("gemini_live", True, None, None, None),
    ],
)
def test_provider_resolution(monkeypatch, selected, allowed, sarvam_key, gemini_key, expected):
    monkeypatch.setattr(settings, "VOICE_PROVIDER", selected)
    monkeypatch.setattr(settings, "ALLOW_UNCHECKED_VOICE", allowed)
    monkeypatch.setattr(settings, "SARVAM_API_KEY", sarvam_key)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", gemini_key)
    if expected:
        assert agent.resolve_provider() == expected
    else:
        with pytest.raises(RuntimeError):
            agent.resolve_provider()


@pytest.mark.parametrize(
    "name, value",
    [("AGENT_ID", None), ("AGENT_TOKEN", None), ("EXPECTED_AGENT_ID", "another-agent")],
)
def test_bad_startup_config_is_rejected(monkeypatch, name, value):
    agent.validate_voice_config()
    monkeypatch.setattr(settings, name, value)
    with pytest.raises(RuntimeError):
        agent.validate_voice_config()


async def test_inbound_call_is_rejected_without_database_work(db, post_call, hangups, pipelines):
    await start(None)
    assert hangups == [{"call_id": "call-1", "cause": "NORMAL_CLEARING"}]
    assert db.updates == [] and pipelines == []
    assert post_call.finalized == post_call.aborted == []


async def test_ghost_session_is_aborted(db, post_call, hangups, pipelines):
    db.context_error = ValueError("missing")
    await start(METADATA)
    assert pipelines == []
    assert len(hangups) == 1
    assert post_call.aborted == [("log-1", "parent-1", "voice_session_failed")]
    assert post_call.finalized == []


async def test_closed_call_log_only_hangs_up(db, post_call, hangups, pipelines):
    db.log = {"status": "failed"}
    await start(METADATA)
    assert len(hangups) == 1
    assert db.updates == [] and pipelines == []
    assert post_call.finalized == post_call.aborted == []


async def test_greets_once_then_finalizes_once(db, post_call, hangups, pipelines):
    task = start(METADATA)
    await until(lambda: pipelines)
    call = pipelines[0]
    assert db.updates == [("log-1", {"status": "in-progress"})]
    assert call.session.parent_context["memory"] == "Knee was sore yesterday."

    await call.transport.join()
    await call.transport.join()
    await until(lambda: call.greetings)
    await asyncio.sleep(0.05)
    assert call.greetings == 1

    await call.session.on_user_text("haan main theek hoon")
    call.session.add_line("Assistant", "बहुत अच्छा।")
    await call.transport.leave()
    await asyncio.wait_for(task, 5)
    assert len(hangups) == 1  # fallback: nothing had confirmed a hangup
    assert post_call.aborted == []
    assert post_call.finalized == [
        {
            "call_id": "log-1",
            "transcript": "User: haan main theek hoon\nAssistant: बहुत अच्छा।",
            "medicine_context": False,
            "emergency": False,
            "precaution": False,
            "responded": [],  # no question of ours was put
            "accepted_metrics": {},
            "dynamic_reschedule": None,
            "voicemail": False,
            "assistant_failed": False,
        }
    ]


async def test_cancelled_session_is_still_finalized_once(db, post_call, hangups, pipelines):
    task = start(METADATA)
    await until(lambda: pipelines)

    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await until(lambda: post_call.finalized or post_call.aborted)
    await asyncio.sleep(0.05)
    assert len(post_call.finalized) + len(post_call.aborted) == 1
    assert len(hangups) == 1


async def test_cancel_during_context_load_aborts(db, post_call, pipelines, monkeypatch):
    loading = asyncio.Event()

    async def hang(parent_id):
        loading.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(agent.database, "get_parent_context", hang)
    task = start(METADATA)
    await loading.wait()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await until(lambda: post_call.aborted)
    assert len(post_call.aborted) == 1 and post_call.finalized == []


@pytest.mark.parametrize("heard", [False, True])
async def test_crashed_pipeline(db, post_call, hangups, pipelines, monkeypatch, heard):
    async def crash(self):
        if heard:
            await self.session.on_user_text("haan boliye")
        raise RuntimeError("boom")

    monkeypatch.setattr(FakePipeline, "run", crash)
    await start(METADATA)
    assert len(hangups) == 1
    assert len(post_call.finalized) == int(heard)
    assert len(post_call.aborted) == int(not heard)


async def test_a_breakdown_is_passed_on(db, post_call, pipelines):
    task = start(METADATA)
    await until(lambda: pipelines)
    pipelines[0].session.assistant_failed = True
    await pipelines[0].stop()
    await task
    assert post_call.finalized[0]["assistant_failed"] is True


@pytest.mark.parametrize("name", ["get_call_log", "update_call_log", "get_parent_context"])
async def test_a_brief_database_error_does_not_drop_the_call(
    db, post_call, pipelines, monkeypatch, name
):
    real = getattr(agent.database, name)
    failures = [ConnectionError("reset")]

    async def flaky(*args):
        if failures:
            raise failures.pop()
        return await real(*args)

    monkeypatch.setattr(agent.database, name, flaky)
    task = start(METADATA)
    await until(lambda: pipelines)
    await pipelines[0].stop()
    await task
    assert post_call.aborted == [] and len(post_call.finalized) == 1


async def test_maximum_call_length(db, post_call, hangups, pipelines, monkeypatch):
    monkeypatch.setattr(agent, "MAX_CALL_SECONDS", 0.05)
    await asyncio.wait_for(start(METADATA), 5)
    assert len(hangups) == 1  # not hung up a second time by the fallback
    assert len(post_call.finalized) == 1


async def test_earlier_reschedule_is_remembered(db, post_call, pipelines):
    db.calls_today = [{"extracted_data": {"dynamic_reschedule": {"delay_minutes": 30}}}]
    task = start(METADATA)
    await until(lambda: pipelines)
    assert pipelines[0].session.rescheduled_earlier_today
    await pipelines[0].stop()
    await task


async def test_reconnect_backoff_doubles_caps_and_resets(monkeypatch):
    # Seven failures, one good connection that then drops, one more failure.
    outcomes = [False] * 7 + [True, False]
    delays = []

    class FakeSignalingAgent:
        def __init__(self):
            self.was_connected = False

        async def connect(self):
            if not outcomes:
                raise asyncio.CancelledError
            self.was_connected = outcomes.pop(0)
            if not self.was_connected:
                raise ConnectionError

        async def shutdown(self):
            pass

    async def record(delay):
        delays.append(delay)

    monkeypatch.setattr(agent, "SignalingAgent", FakeSignalingAgent)
    monkeypatch.setattr(agent.asyncio, "sleep", record)
    with pytest.raises(asyncio.CancelledError):
        await agent.start_agent()
    assert delays == [5, 10, 20, 40, 60, 60, 60, 5, 10]


async def test_signaling_agent_keeps_app_logging_and_signals(monkeypatch, capsys):
    loop = asyncio.get_running_loop()
    handlers = []
    monkeypatch.setattr(loop, "add_signal_handler", lambda *args: handlers.append(args))
    signaling = agent.SignalingAgent()

    async def connect(url, auth):
        assert auth == {"agent_id": "agent-under-test", "token": "test-agent-token"}

    async def wait():
        return None

    monkeypatch.setattr(signaling.sio, "connect", connect)
    monkeypatch.setattr(signaling.sio, "wait", wait)
    await signaling.connect()
    agent.logger.info("still visible")
    assert signaling.was_connected and handlers == []
    assert "still visible" in capsys.readouterr().out


async def test_r26_wrong_parent_never_opens_line(db, post_call, hangups, pipelines):
    db.log = {"parent_id": "another", "status": "pending"}
    await asyncio.wait_for(start(METADATA), timeout=1)
    assert not pipelines and not db.updates and not post_call.aborted and not post_call.finalized


async def test_r26_wrong_loaded_context_leaves_log_untouched(db, post_call, hangups, pipelines):
    db.context["id"] = "another"
    await asyncio.wait_for(start(METADATA), timeout=1)
    assert not pipelines and not db.updates and not post_call.aborted and not post_call.finalized
