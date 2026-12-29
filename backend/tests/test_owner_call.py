"""Real auth, storage and one-shot dispatch, without a telephone or outbound network."""
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db.query import DatabaseError, Statement
from app.security import passwords, tokens
from app.services import piopiy_calls, local_scheduler, task_queue
from config import settings

OWNER = "user-1"
NUMBER = "+919999900001"
AGENT = "00000000-0000-4000-8000-000000000002"
CALL = "00000000-0000-4000-8000-000000000003"
BODY = {"number": NUMBER, "consent": True}


@pytest.fixture
def isolated(monkeypatch, db):
    from app.services import owner_call as owner

    values = dict(
        APP_ENV="production", OWNER_CALL_ONLY=True, OWNER_ACCOUNT_ID=OWNER, OWNER_DESTINATION=NUMBER,
        OWNER_LIMITS_VERIFIED=True, ALLOW_REGISTRATION=False, DB_BACKEND="d1", IS_PULL_REQUEST=False,
        AGENT_ID=AGENT, EXPECTED_AGENT_ID=AGENT, AGENT_TOKEN="fake-agent",
        PIOPIY_CALLER_ID="919999900000", PIOPIY_API_TOKEN="fake-api",
        SARVAM_API_KEY="fake-sarvam", GEMINI_API_KEY="unused",
    )
    for key, value in values.items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(settings, "RENDER_GIT_COMMIT", "a" * 40)
    monkeypatch.setattr(owner, "within_calling_hours", lambda zone: True)
    db.add("user_credentials", {"user_id": OWNER, "password_hash": passwords.hash_password_sync("owner-pass")})
    db.add("user_credentials", {"user_id": "user-2", "password_hash": "unused"})
    owner.arm()
    return owner


def test_ordinary_provider_boundary_refuses_owner_mode(monkeypatch, backend):
    monkeypatch.setitem(settings.__dict__, "OWNER_CALL_ONLY", True)
    with pytest.raises(RuntimeError):
        piopiy_calls._call_piopiy("dummy", {})
    assert backend.dialer.calls == []


def test_single_winner_and_no_rearm(isolated):
    def submit(_):
        try:
            return isolated.consume(OWNER, 0, NUMBER)
        except isolated.Refused:
            return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(submit, range(20)))
    assert len([x for x in results if x]) == 1
    with pytest.raises(DatabaseError):
        isolated.arm()
    assert submit(None) is None


@pytest.mark.parametrize("user,version,number", [
    ("user-2", 0, NUMBER), (OWNER, 1, NUMBER), (OWNER, 0, NUMBER[:-1] + "3"),
    (OWNER, 0, NUMBER[1:]), (OWNER, 0, NUMBER + "\n"), (OWNER, 0, "+９１９９９９９００００１"),
])
def test_wrong_identity_or_destination(isolated, user, version, number):
    with pytest.raises(isolated.Refused):
        isolated.consume(user, version, number)
    assert isolated.consume(OWNER, 0, NUMBER)


@pytest.mark.parametrize("setting,value", [
    ("OWNER_LIMITS_VERIFIED", False), ("ALLOW_REGISTRATION", True),
    ("VOICE_AGENT_ENABLED", True), ("SARVAM_API_KEY", ""), ("VOICE_PROVIDER", "gemini_live"),
    ("EXPECTED_AGENT_ID", "other"), ("GLOBAL_COMMUNICATIONS_STOP", True),
    ("OWNER_DESTINATION", "+919999900000"), ("DB_BACKEND", "sqlite"),
    ("OWNER_DESTINATION", "+919999900009"), ("AGENT_DEBUG", True),
    ("RENDER_GIT_COMMIT", "b" * 40), ("RENDER_GIT_COMMIT", ""),
    ("APP_ENV", "development"), ("IS_PULL_REQUEST", True), ("IS_PULL_REQUEST", None),
])
def test_configuration_drift_refused(isolated, monkeypatch, setting, value):
    monkeypatch.setattr(settings, setting, value)
    with pytest.raises(isolated.Refused):
        isolated.consume(OWNER, 0, settings.OWNER_DESTINATION)


def test_lost_commit_ack_never_redials(isolated, db):
    db.lost.append(("owner_call", "consume", DatabaseError("commit response lost")))
    with pytest.raises(DatabaseError):
        isolated.consume(OWNER, 0, NUMBER)
    with pytest.raises(isolated.Refused):
        isolated.consume(OWNER, 0, NUMBER)


async def test_no_recovery_or_automatic_delivery(isolated, db):
    assert not await task_queue.enqueue("/api/calls/execute-retry", {}, 0)
    with pytest.raises(RuntimeError):
        await local_scheduler.tick()
    assert not local_scheduler._timers
    with pytest.raises(RuntimeError):
        await piopiy_calls.submit_piopiy_call(
            caller_id="any", to_number=NUMBER, agent_id=AGENT, options={}, variables={}
        )


def test_owner_app(isolated, monkeypatch):
    import runpy

    submissions = []

    async def run(attempt):
        submissions.append(attempt)

    monkeypatch.setattr(piopiy_calls, "run_owner_call", run)
    with TestClient(runpy.run_module("main")["app"]) as client:
        assert client.get("/owner-call").status_code == 200
        for path in ("auth/register", "calls/trigger/p", "calls/status-callback",
                     "calls/execute-retry", "calls/execute-busy-callback", "calls/monitor-timeout",
                     "cron/trigger-daily-calls", "cron/monthly-reset", "speech", "parents"):
            assert client.post("/api/" + path, json={}).status_code == 404
        assert client.post("/owner-call/start", json=BODY).status_code == 401
        client.headers["Authorization"] = "Bearer " + tokens.issue("user-2", 0)
        assert client.post("/owner-call/start", json=BODY).status_code == 403
        client.headers["Authorization"] = "Bearer " + tokens.issue(OWNER, 0)
        assert client.post("/owner-call/start", json=BODY).status_code == 403
        assert client.post("/owner-call/login", json={
            "email": "one@example.com", "password": "wrong",
        }).status_code == 401
        login = client.post("/owner-call/login", json={"email":"one@example.com","password":"owner-pass"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        for body in ({"number": NUMBER}, dict(BODY, consent=False), dict(BODY, consent=1),
                     dict(BODY, agent_id=AGENT), dict(BODY, number=NUMBER + "0")):
            result = client.post("/owner-call/start", json=body)
            assert result.status_code in (403, 422)
            assert NUMBER not in result.text
        assert submissions == []
        assert client.post("/owner-call/start", json=BODY).status_code == 202
        assert client.post("/owner-call/start", json=BODY).status_code == 403
        assert len(submissions) == 1
        assert client.post("/owner-call/stop").status_code == 200
        assert not isolated.active(submissions[0])


def test_stop_before_submit(isolated):
    isolated.stop(OWNER)
    with pytest.raises(isolated.Refused):
        isolated.consume(OWNER, 0, NUMBER)


def test_control_blocks_at_claim(isolated, db):
    db.run(Statement("UPDATE system_controls SET communications_stopped=1", (), "system_controls", "update"))
    with pytest.raises(isolated.Refused):
        isolated.consume(OWNER, 0, NUMBER)


@pytest.mark.parametrize("status", [200, 307, 429, 503, None])
async def test_exact_wire_and_no_transport_retry(isolated, monkeypatch, status):
    attempt = isolated.consume(OWNER, 0, NUMBER)
    requests = []

    async def wire(self, request):
        requests.append(request)
        if status is None:
            raise httpx.ReadTimeout("lost")
        return httpx.Response(status, json={"call_id": CALL}, headers={"Location": "/again"})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", wire)
    if status == 200:
        assert await piopiy_calls.submit_owner_call(attempt) == CALL
    else:
        with pytest.raises((httpx.HTTPError, isolated.Refused)):
            await piopiy_calls.submit_owner_call(attempt)
    with pytest.raises(isolated.Refused):
        await piopiy_calls.submit_owner_call(attempt)
    assert len(requests) == 1
    assert str(requests[0].url) == "https://rest.piopiy.com/v3/voice/ai/call"
    assert json.loads(requests[0].content) == {
        "to_number": NUMBER[1:], "caller_id": "919999900000", "agent_id": AGENT,
        "options": {"record": False, "ring_timeout_sec": 15, "max_duration_sec": 45},
        "variables": {"owner_attempt": attempt.nonce},
    }


async def test_revoked_after_claim(isolated, db):
    attempt = isolated.consume(OWNER, 0, NUMBER)
    db.run(Statement("UPDATE user_credentials SET token_version=1", (), "user_credentials", "update"))
    with pytest.raises(isolated.Refused):
        await piopiy_calls.submit_owner_call(attempt)


async def test_lost_dispatch_ack_blocks_replay(isolated, db):
    attempt = isolated.consume(OWNER, 0, NUMBER)
    db.lost.append(("owner_call", "dispatch", DatabaseError("lost")))
    with pytest.raises(DatabaseError):
        await piopiy_calls.submit_owner_call(attempt)
    with pytest.raises(isolated.Refused):
        await piopiy_calls.submit_owner_call(attempt)


async def test_stopped_while_waiting_for_dispatch_ack(isolated, monkeypatch):
    attempt = isolated.consume(OWNER, 0, NUMBER)
    dispatch = isolated.dispatch

    def stop_during_dispatch(grant):
        dispatch(grant)
        isolated.disarm()

    monkeypatch.setattr(isolated, "dispatch", stop_during_dispatch)
    with pytest.raises(isolated.Refused):
        await piopiy_calls.submit_owner_call(attempt)


async def test_session_binding_and_replay(isolated, monkeypatch):
    from app.voice import owner_session

    attempt = isolated.consume(OWNER, 0, NUMBER)
    isolated.dispatch(attempt)
    session = owner_session.OwnerSession(attempt)
    joined = []

    async def converse():
        joined.append(True)

    monkeypatch.setattr(session, "converse", converse)
    session.acknowledge(CALL)
    invite = dict(call_id=CALL, agent_id=AGENT, from_number="919999900000",
                  to_number=NUMBER, metadata={"owner_attempt": attempt.nonce})
    for field in invite:
        await session.join(**{**invite, field: "other"})
    assert not joined
    await asyncio.gather(session.join(**invite), session.join(**invite))
    assert joined == [True]
    await session.join(**invite)
    assert joined == [True]


def test_expiry_and_operator_disarm(isolated, db):
    db.run(Statement("UPDATE owner_call SET expires=unixepoch()-1", (), "owner_call", "update"))
    with pytest.raises(isolated.Refused):
        isolated.consume(OWNER, 0, NUMBER)
    assert not isolated.disarmed()
    isolated.disarm()
    isolated.disarm()
    assert isolated.disarmed()
    with pytest.raises(DatabaseError):
        isolated.arm()


async def test_no_fallback_or_ordinary_background_actors(isolated, monkeypatch):
    from app.services import call_manager, call_workers, due_calls
    from app.voice import agent

    assert await call_manager.resume_follow_ups() == 0
    assert await call_workers.recover_stuck_calls() == 0
    assert (await due_calls.run_due_calls())["triggered"] == 0
    for worker in (call_workers.execute_retry, call_workers.execute_busy_callback,
                   call_workers.monitor_timeout):
        assert (await worker(None))["status"] == "cancelled"
    with pytest.raises(RuntimeError):
        await agent.start_agent()
    monkeypatch.setattr(settings, "SARVAM_API_KEY", None)
    with pytest.raises(RuntimeError):
        agent.resolve_provider()


@pytest.mark.parametrize("status", [200, 307, 401, 429, 503, None])
async def test_owner_hangup_wire_once(isolated, monkeypatch, status):
    from app.voice import owner_session

    session = owner_session.OwnerSession(isolated.consume(OWNER, 0, NUMBER))
    session.acknowledge(CALL)
    requests = []
    clients = []
    original = httpx.AsyncClient.__init__

    def observe(self, *args, **kwargs):
        original(self, *args, **kwargs)
        clients.append((self.trust_env, self.follow_redirects, self.timeout))

    async def wire(self, request):
        requests.append(request)
        if status is None:
            raise httpx.ReadTimeout("lost")
        return httpx.Response(status, json={"success": True}, headers={"Location": "/again"})

    monkeypatch.setattr(httpx.AsyncClient, "__init__", observe)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", wire)
    # Tool and cleanup can race, including after an ambiguous network outcome.
    results = await asyncio.gather(session.hangup.hang_up(), session.hangup.hang_up())
    assert len(requests) == 1
    assert clients == [(False, False, httpx.Timeout(5))]
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://rest.piopiy.com/v3/voice/call/hangup"
    assert request.headers["Authorization"] == "Bearer fake-api"
    assert json.loads(request.content) == {"call_id": CALL, "cause": "NORMAL_CLEARING"}
    assert results == [status == 200] * 2


async def test_owner_hangup_survives_cancelled_tool(isolated, monkeypatch):
    from app.voice import owner_session

    session = owner_session.OwnerSession(isolated.consume(OWNER, 0, NUMBER))
    session.acknowledge(CALL)
    started, release = asyncio.Event(), asyncio.Event()
    requests = []

    async def wire(self, request):
        requests.append(request)
        started.set()
        await release.wait()
        return httpx.Response(200, json={"success": False})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", wire)
    tool = asyncio.create_task(session.hangup.hang_up())
    await asyncio.wait_for(started.wait(), 2)
    tool.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tool
    release.set()
    assert await session.hangup.hang_up() is False
    assert len(requests) == 1


async def test_kill_switch_cancels_ring_and_disconnects(isolated, monkeypatch):
    from app.voice import owner_session

    attempt = isolated.consume(OWNER, 0, NUMBER)
    events = []

    class Signaling:
        connected = False

        def __init__(self, agent_id, agent_token, join, signaling_url, **kwargs):
            self.sio = self
            self.agent_id = agent_id
            self.agent_token = agent_token
            self.signaling_url = signaling_url

        async def connect(self, *args, **kwargs):
            self.connected = True

        async def shutdown(self):
            events.append("shutdown")

    async def submit(grant):
        isolated.dispatch(grant)
        events.append("submit")
        isolated.stop(OWNER)
        return CALL

    async def wire(self, request):
        events.append(json.loads(request.content)["call_id"])
        return httpx.Response(200, json={"success": True})

    monkeypatch.setattr(owner_session, "Agent", Signaling)
    monkeypatch.setattr(piopiy_calls, "submit_owner_call", submit)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", wire)
    await piopiy_calls.run_owner_call(attempt)
    assert events[0] == "submit"
    assert sorted(events[1:]) == sorted([CALL, "shutdown"])
