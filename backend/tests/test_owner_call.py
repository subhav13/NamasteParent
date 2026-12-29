"""Real auth, storage and one-shot dispatch, without a telephone or outbound network."""
import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
def configured(monkeypatch, db):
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
    return owner


def console(db, action, sha="a" * 40):
    # Execute the actual operator statements on both local backends.
    sql = (Path(__file__).parents[2] / "docs" / f"owner-{action}.sql").read_text()
    return db.run(Statement(sql.replace("<40-hex>", sha), (), "owner_call", action))


@pytest.fixture
def isolated(configured, db):
    configured.prepare(OWNER, 0, NUMBER)
    assert len(console(db, "approve")) == 1
    return configured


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
    with pytest.raises(isolated.Refused):
        isolated.prepare(OWNER, 0, NUMBER)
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
    with pytest.raises(isolated.Refused):
        isolated.prepare(OWNER, 0, NUMBER)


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


LOGIN = {"email": "invite@example.com", "password": "synthetic-owner-pass"}
NEW_OWNER = "00000000-0000-4000-8000-000000000007"


@pytest.fixture
def invite(configured, monkeypatch):
    from app.services import auth_service

    monkeypatch.setattr(auth_service, "limiter", auth_service.LoginLimiter())
    monkeypatch.setattr(settings, "OWNER_ACCOUNT_ID", NEW_OWNER)
    for key, value in {
        "OWNER_ENROLLMENT_EMAIL": LOGIN["email"],
        "OWNER_ENROLLMENT_VERIFIER": passwords.hash_password_sync(LOGIN["password"]),
        "OWNER_ENROLLMENT_DEADLINE": str(int(time.time()) + 600),
    }.items():
        monkeypatch.setitem(settings.__dict__, key, value)
    return configured


def owner_client():
    from app.routers.owner_call import create_app

    return TestClient(create_app())


def sign_in(client, credentials=LOGIN):
    response = client.post("/owner-call/login", json=credentials)
    assert response.status_code == 200
    client.headers["Authorization"] = "Bearer " + response.json()["access_token"]


def rows(db, sql, *args):
    return db.run(Statement(sql, args, "owner_call", "select"))


def test_private_enrollment_prepare_and_approval(invite, db, monkeypatch):
    submissions = []

    async def run(attempt):
        submissions.append(attempt)

    monkeypatch.setattr(piopiy_calls, "run_owner_call", run)
    with owner_client() as client:
        assert client.post("/owner-call/prepare", json=BODY).status_code == 401
        assert client.post("/owner-call/arm", json={}).status_code == 404
        assert client.get("/owner-call/status").status_code == 404
        assert client.post("/api/auth/register", json=LOGIN).status_code == 404
        assert "Prepare test" in client.get("/owner-call").text
        for wrong in (dict(LOGIN, email="wrong@example.com"), dict(LOGIN, password="wrong")):
            assert client.post("/owner-call/login", json=wrong).status_code == 401
        assert not rows(db, "SELECT id FROM owner_enrollment")
        sign_in(client)
        assert rows(db, "SELECT id FROM owner_enrollment") == [{"id": 1}]
        assert not rows(db, "SELECT id FROM owner_call")
        for bad in (dict(BODY, consent=False), dict(BODY, number=NUMBER[1:]),
                    dict(BODY, consent=1), dict(BODY, expires=123)):
            assert client.post("/owner-call/prepare", json=bad).status_code in (403, 422)
        assert client.post("/owner-call/prepare", json=BODY).status_code == 200
        assert client.post("/owner-call/prepare", json=BODY).status_code == 403
        pending, = rows(db, "SELECT state,expires,release_sha FROM owner_call")
        assert pending == dict(state="PREPARED", release_sha="a"*40,
                               expires=int(settings.OWNER_ENROLLMENT_DEADLINE))
        assert client.post("/owner-call/start", json=BODY).status_code == 403
        assert not console(db, "approve", "b"*40)
        rows(db, "UPDATE system_controls SET communications_stopped=1")
        assert not console(db, "approve")
        rows(db, "UPDATE system_controls SET communications_stopped=0")
        assert not submissions
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: console(db, "approve"), range(4)))
        assert [r for r in results if r] == [[dict(pending, id=1, state="ARMED")]]
        assert not submissions
        assert client.post("/owner-call/start", json=BODY).status_code == 202
        assert client.post("/owner-call/start", json=BODY).status_code == 403
        assert len(submissions) == 1


@pytest.mark.parametrize("field", ["EMAIL", "VERIFIER", "DEADLINE"])
def test_normal_mode_rejects_leftover_enrollment(monkeypatch, field):
    from app.startup import validate_startup

    validate_startup()
    monkeypatch.setitem(settings.__dict__, "OWNER_ENROLLMENT_" + field, "leftover")
    with pytest.raises(RuntimeError, match="Owner"):
        validate_startup()


@pytest.mark.parametrize("field,value", [
    ("EMAIL", None), ("EMAIL", "Bad@Example.com"), ("VERIFIER", "invalid"),
    ("VERIFIER", passwords.NO_ACCOUNT), ("DEADLINE", "1"), ("DEADLINE", "9999999999"),
    ("DEADLINE", "bad"),
])
def test_invalid_enrollment_config(invite, monkeypatch, field, value):
    monkeypatch.setitem(settings.__dict__, "OWNER_ENROLLMENT_" + field, value)
    with pytest.raises(invite.Refused):
        invite.validate()


def test_no_bootstrap_fallback_after_password_change(invite, db):
    with owner_client() as client:
        sign_in(client)
        rows(db, "UPDATE user_credentials SET password_hash=?,token_version=1 WHERE user_id=?",
             passwords.hash_password_sync("new-password"), NEW_OWNER)
        assert client.post("/owner-call/login", json=LOGIN).status_code == 401
        assert client.post("/owner-call/prepare", json=BODY).status_code == 403
        sign_in(client, dict(LOGIN, password="new-password"))
        assert client.post("/owner-call/prepare", json=BODY).status_code == 200
        assert client.post("/owner-call/stop").status_code == 200
        assert invite.disarmed() and not console(db, "approve")


@pytest.mark.parametrize("collision", ["id", "email", "deleted", "marker", "expired", "stop"])
def test_enrollment_is_insert_only(invite, db, monkeypatch, collision):
    if collision == "marker":
        rows(db, "INSERT INTO owner_enrollment(id) VALUES(1)")
    elif collision == "stop":
        console(db, "disarm")
    elif collision in ("id", "email", "deleted"):
        db.add("users", {"id": NEW_OWNER if collision != "email" else "another",
                         "email": LOGIN["email"] if collision != "id" else "taken@example.com",
                         "deleted_at": "2026-01-01T00:00:00.000000+00:00" if collision=="deleted" else None})
    with owner_client() as client:
        if collision == "expired":
            monkeypatch.setattr(settings, "OWNER_ENROLLMENT_DEADLINE", str(int(time.time()) - 1))
        result = client.post("/owner-call/login", json=LOGIN)
        assert result.status_code == 401
        assert LOGIN["email"] not in result.text
    assert not rows(db, "SELECT 1 FROM user_credentials WHERE user_id=?", NEW_OWNER)
    assert bool(rows(db, "SELECT id FROM owner_enrollment")) == (collision == "marker")


def test_lost_enrollment_ack_then_login(invite, db, monkeypatch):
    batch = db.batch
    writes = []

    def lost(statements):
        writes.append([s.table for s in statements])
        batch(statements)
        raise DatabaseError("lost ack")

    monkeypatch.setattr(db, "batch", lost)
    with owner_client() as client:
        assert client.post("/owner-call/login", json=LOGIN).status_code == 503
        sign_in(client)
    assert writes == [["owner_enrollment", "users", "user_credentials"]]


@pytest.mark.parametrize("state", ["empty", "PREPARED", "ARMED", "CONSUMED", "DISPATCHED", "STOPPED"])
def test_console_disarm_permanent(configured, db, state):
    if state != "empty":
        configured.prepare(OWNER, 0, NUMBER)
        if state != "PREPARED":
            console(db, "approve")
        if state in ("CONSUMED", "DISPATCHED"):
            attempt = configured.consume(OWNER, 0, NUMBER)
            if state == "DISPATCHED":
                configured.dispatch(attempt)
        if state == "STOPPED":
            configured.disarm()
    for _ in range(2):
        assert console(db, "disarm") == [{"id": 1, "state": "STOPPED"}]
    assert not console(db, "approve")
    assert rows(db, "SELECT binding,expires,attempt,release_sha FROM owner_call") == [
        dict(binding="", expires=0, attempt=None, release_sha="")]
    with pytest.raises(configured.Refused):
        configured.prepare(OWNER, 0, NUMBER)


def test_prepare_lost_ack_and_expiry(configured, db):
    db.lose_response("owner_call", "prepare", DatabaseError("lost"))
    with pytest.raises(DatabaseError):
        configured.prepare(OWNER, 0, NUMBER)
    with pytest.raises(configured.Refused):
        configured.prepare(OWNER, 0, NUMBER)
    rows(db, "UPDATE owner_call SET expires=unixepoch()+75")
    assert not console(db, "approve")


def test_owner_id_collision_cannot_authenticate_different_email(invite, db):
    other = dict(LOGIN, email="different@example.com")
    db.add("users", {"id": NEW_OWNER, "email": other["email"]})
    db.add("user_credentials", {"user_id": NEW_OWNER, "password_hash": settings.OWNER_ENROLLMENT_VERIFIER})
    with owner_client() as client:
        for credentials in (LOGIN, other):
            assert client.post("/owner-call/login", json=credentials).status_code == 401


def test_parallel_first_login_single_batch_winner(invite, db, monkeypatch):
    from threading import Barrier

    barrier = Barrier(2, timeout=10)
    batch = db.batch

    def race(statements):
        barrier.wait()
        return batch(statements)

    monkeypatch.setattr(db, "batch", race)
    with owner_client() as client, ThreadPoolExecutor(max_workers=2) as pool:
        def attempt(_):
            return client.post("/owner-call/login", json=LOGIN).status_code
        assert sorted(pool.map(attempt, range(2))) == [200, 401]
        sign_in(client)
    assert len(rows(db, "SELECT id FROM owner_enrollment")) == 1
    assert len(rows(db, "SELECT user_id FROM user_credentials WHERE user_id=?", NEW_OWNER)) == 1


def test_deadline_enforced_inside_batch(invite, db, monkeypatch):
    from app.services import owner_enrollment

    original = owner_enrollment._insert

    def delayed(owner, email, verifier, deadline):
        original(owner, email, verifier, str(int(time.time()) - 1))

    monkeypatch.setattr(owner_enrollment, "_insert", delayed)
    with owner_client() as client:
        assert client.post("/owner-call/login", json=LOGIN).status_code == 401
    assert not rows(db, "SELECT id FROM owner_enrollment")
    assert not rows(db, "SELECT id FROM users WHERE id=?", NEW_OWNER)


def test_limiter_runs_before_lookup(invite, db):
    from app.services import auth_service

    for _ in range(auth_service.MAX_ATTEMPTS):
        assert auth_service.limiter.attempt(NEW_OWNER)
    db.fail("users", "select", DatabaseError("should not query"))
    with owner_client() as client:
        assert client.post("/owner-call/login", json=LOGIN).status_code == 429


def test_private_setup_helper(invite, monkeypatch, capsys):
    from app.owner_setup import make_settings

    with pytest.raises(ValueError):
        make_settings("short", "short")
    with pytest.raises(ValueError):
        make_settings(LOGIN["password"], "different")
    fields = make_settings(LOGIN["password"], LOGIN["password"])
    assert set(fields) == {"OWNER_ACCOUNT_ID", "OWNER_ENROLLMENT_VERIFIER", "OWNER_ENROLLMENT_DEADLINE"}
    for key, value in fields.items():
        assert LOGIN["password"] not in value
        monkeypatch.setattr(settings, key, value)
    invite.validate()
    assert passwords.verify_password_sync(LOGIN["password"], fields["OWNER_ENROLLMENT_VERIFIER"])
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("change", ["cost", "salt", "key", "scheme"])
def test_only_canonical_verifier(invite, monkeypatch, change):
    parts = settings.OWNER_ENROLLMENT_VERIFIER.split("$")
    parts[{"cost": 1, "salt": 4, "key": 5, "scheme": 0}[change]] = "1234"
    monkeypatch.setattr(settings, "OWNER_ENROLLMENT_VERIFIER", "$".join(parts))
    with pytest.raises(invite.Refused):
        invite.validate()


def test_stale_release_and_revoked_account_cannot_prepare(invite, db, monkeypatch):
    with owner_client() as client:
        sign_in(client)
        with monkeypatch.context() as patch:
            patch.setattr(settings, "RENDER_GIT_COMMIT", "b"*40)
            assert client.post("/owner-call/prepare", json=BODY).status_code == 403
        rows(db, "UPDATE users SET deleted_at='2026-01-01T00:00:00.000000+00:00' WHERE id=?", NEW_OWNER)
        assert client.post("/owner-call/prepare", json=BODY).status_code == 403
        assert client.post("/owner-call/login", json=LOGIN).status_code == 401
    assert not rows(db, "SELECT id FROM owner_call")


def test_failed_last_insert_rolls_back_account_and_marker(invite, db, monkeypatch):
    batch = db.batch

    def collide(statements):
        # Simulate a conflict at the final statement, after the first two inserts.
        last = statements[-1]
        duplicate = Statement(last.sql, (OWNER, last.params[1]), last.table, last.op)
        return batch([*statements[:-1], duplicate])

    with owner_client() as client:
        with monkeypatch.context() as patch:
            patch.setattr(db, "batch", collide)
            result = client.post("/owner-call/login", json=LOGIN)
            assert result.status_code == 401
        assert not rows(db, "SELECT id FROM owner_enrollment")
        assert not rows(db, "SELECT id FROM users WHERE id=?", NEW_OWNER)
        sign_in(client)


def test_lost_console_receipt_never_reapproves(configured, db):
    configured.prepare(OWNER, 0, NUMBER)
    db.lose_response("owner_call", "approve", DatabaseError("lost"))
    with pytest.raises(DatabaseError):
        console(db, "approve")
    assert not console(db, "approve")
    assert rows(db, "SELECT state FROM owner_call") == [{"state": "ARMED"}]
    rows(db, "UPDATE owner_call SET release_sha=?", "b"*40)
    with pytest.raises(configured.Refused):
        configured.consume(OWNER, 0, NUMBER)
    assert console(db, "disarm") == [{"id": 1, "state": "STOPPED"}]
