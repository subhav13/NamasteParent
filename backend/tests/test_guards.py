"""Sign-in outages, limits on outgoing calls and why a call failed."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fake_supabase import api_error
from fastapi import HTTPException

from app import dependencies
from app.schemas import RetryCallRequest, TimeoutMonitorRequest
from app.services import call_workers, post_call
from app.services.call_manager import calls_in_last_day
from app.services.due_calls import run_due_calls
from app.utils.scheduling import utc_now
from config import settings
from conftest import USER_ID

PARENT = {
    "name": "Sunita",
    "child_name": "Ravi",
    "phone_number": "+919876500000",
    "consent_confirmed": True,
}


def ago(**delta):
    return (utc_now() - timedelta(**delta)).isoformat()


# --- sign-in -----------------------------------------------------------------


class AuthFailure(Exception):
    """Shaped like the auth library's errors, which carry the HTTP status."""

    def __init__(self, status=None):
        self.status = status


@pytest.mark.parametrize(
    "error,expected",
    [
        (AuthFailure(401), 401),
        (AuthFailure(403), 401),
        (AuthFailure(0), 503),  # the server could not be reached
        (AuthFailure(429), 503),
        (AuthFailure(502), 503),
        (ConnectionError("reset"), 503),
        (TimeoutError(), 503),
    ],
)
@pytest.mark.asyncio
async def test_only_a_rejected_token_signs_the_user_out(db, monkeypatch, error, expected):
    def fetch(token):
        raise error

    monkeypatch.setattr(dependencies, "_fetch_auth_user", fetch)
    with pytest.raises(HTTPException) as failure:
        await dependencies.get_current_user_id("Bearer token")
    assert failure.value.status_code == expected


@pytest.mark.asyncio
async def test_a_database_outage_does_not_sign_the_user_out(db, monkeypatch):
    user = SimpleNamespace(user=SimpleNamespace(id=USER_ID))
    monkeypatch.setattr(dependencies, "_fetch_auth_user", lambda token: user)
    db.fail("users", "select", api_error("XX000"))
    with pytest.raises(HTTPException) as failure:
        await dependencies.get_current_user_id("Bearer token")
    assert failure.value.status_code == 503


# --- which numbers can be called ---------------------------------------------


def test_other_countries_are_refused_unless_configured(client, backend, monkeypatch):
    abroad = PARENT | {"phone_number": "+88216123456"}
    response = client.post("/api/parents", json=abroad)
    assert response.status_code == 400 and "+91" in response.json()["detail"]

    monkeypatch.setattr(settings, "ALLOWED_PHONE_PREFIXES", "+91, +1")
    assert client.post("/api/parents", json=abroad).status_code == 400
    american = PARENT | {"phone_number": "+14155550100"}
    assert client.post("/api/parents", json=american).status_code == 201
    monkeypatch.setattr(settings, "ALLOWED_PHONE_PREFIXES", "+")
    assert client.post("/api/parents", json=abroad).status_code == 201


def test_a_number_cannot_be_changed_to_a_refused_one(client, add_parent):
    parent = add_parent()
    body = {"phone_number": "+88216123456", "consent_confirmed": True}
    assert client.put(f"/api/parents/{parent['id']}", json=body).status_code == 400
    assert parent["phone_number"].startswith("+91")


@pytest.mark.asyncio
async def test_a_stored_number_outside_the_list_is_never_dialled(
    client, backend, queue, add_parent
):
    parent = add_parent(phone_number="+88216123456", next_call_at=ago(minutes=1))
    assert client.post(f"/api/calls/trigger/{parent['id']}", json={}).status_code == 400
    await run_due_calls()
    assert backend.dialer.calls == [] and queue == []


# --- how many calls ----------------------------------------------------------


@pytest.fixture
def used_up(monkeypatch, add_parent, add_log):
    """A user at the limit, partly through someone they have since removed."""
    monkeypatch.setattr(settings, "MAX_DAILY_CALLS_PER_USER", 3)
    removed = add_parent(is_active=False, deleted_at=ago(hours=1))
    for _ in range(3):
        add_log(removed, status="failed", created_at=ago(hours=2))
    add_log(removed, status="failed", created_at=ago(hours=30))  # too old to count
    return add_parent(next_call_at=ago(minutes=1), daily_call_time=utc_now().strftime("%H:%M"))


@pytest.mark.asyncio
async def test_removed_family_members_count_towards_the_limit(used_up):
    assert await calls_in_last_day(USER_ID) == 3


def test_manual_call_over_the_limit(client, backend, queue, used_up):
    response = client.post(f"/api/calls/trigger/{used_up['id']}", json={})
    assert response.status_code == 429
    assert used_up["ad_hoc_calls_remaining"] == 5 and backend.dialer.calls == []


@pytest.mark.parametrize("path", ["scheduled", "retry"])
@pytest.mark.asyncio
async def test_automatic_call_over_the_limit(backend, queue, used_up, monkeypatch, path):
    used_up["timezone"] = "UTC"
    monkeypatch.setattr("app.services.due_calls.within_calling_hours", lambda *a: True)
    if path == "scheduled":
        await run_due_calls()
    else:
        await call_workers.execute_retry(
            RetryCallRequest(parent_id=used_up["id"], attempt_number=2, failed_call_id="x")
        )
    assert backend.dialer.calls == []
    assert queue == []  # trying again would not help


@pytest.mark.asyncio
async def test_calls_under_the_limit_go_through(backend, queue, used_up, monkeypatch):
    monkeypatch.setattr(settings, "MAX_DAILY_CALLS_PER_USER", 4)
    await call_workers.execute_retry(
        RetryCallRequest(parent_id=used_up["id"], attempt_number=2, failed_call_id="x")
    )
    assert len(backend.dialer.calls) == 1


def test_adding_someone_again_does_not_refill_manual_calls(client, backend):
    first = client.post("/api/parents", json=PARENT).json()
    backend.db.row("parents", first["id"])["ad_hoc_calls_remaining"] = 1
    assert client.delete(f"/api/parents/{first['id']}").status_code == 204
    again = client.post("/api/parents", json=PARENT).json()
    assert backend.db.row("parents", again["id"])["ad_hoc_calls_remaining"] == 1


# --- why a call failed -------------------------------------------------------


@pytest.mark.parametrize(
    "transcript,values,reason",
    [
        ("", {"voicemail": True}, "not_answered"),
        ("User: ji", {}, "too_short"),
        ("User: baad mein", {"dynamic_reschedule": {"delay_minutes": 30}}, "parent_busy"),
        ("User: ji", {"assistant_failed": True}, "call_dropped"),
    ],
)
@pytest.mark.asyncio
async def test_finished_call_records_its_reason(
    backend, queue, add_parent, add_log, transcript, values, reason
):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    options = {"accepted_metrics": {}, "dynamic_reschedule": None, "voicemail": False} | values
    await post_call.finalize_call(log["id"], dict(parent), transcript, **options)
    assert (log["status"], log["failure_reason"]) == ("failed", reason)


@pytest.mark.parametrize(
    "connected,reason", [(True, "not_answered"), (False, "system_error")]
)
@pytest.mark.asyncio
async def test_ring_timeout_reason(backend, queue, add_parent, add_log, connected, reason):
    backend.voice.connected = connected
    log = add_log(add_parent())
    await call_workers.monitor_timeout(TimeoutMonitorRequest(call_log_id=log["id"]))
    assert log["failure_reason"] == reason


@pytest.mark.asyncio
async def test_our_own_failures_are_marked(backend, queue, add_parent, add_log):
    parent = add_parent()
    session = add_log(parent, status="in-progress")
    hung = add_log(parent, status="in-progress", created_at=ago(minutes=40))
    await post_call.abort_call(session["id"], parent["id"], "no context")
    await call_workers.recover_stuck_calls()
    assert [session["failure_reason"], hung["failure_reason"]] == ["call_dropped"] * 2


def test_call_history_reports_the_reason(client, add_parent, add_log):
    parent = add_parent()
    add_log(parent, status="failed", failure_reason="system_error")
    assert client.get(f"/api/parents/{parent['id']}/logs").json()[0]["failure_reason"] == (
        "system_error"
    )


@pytest.mark.parametrize(
    "before,status,reason",
    [
        ("pending", "no-answer", "not_answered"),
        ("pending", "failed", "system_error"),
        ("in-progress", "failed", "call_dropped"),
    ],
)
def test_webhook_reason(client, queue, add_parent, add_log, before, status, reason):
    parent = add_parent()
    log = add_log(parent, status=before)
    body = {"status": status, "log_id": log["id"], "parent_id": parent["id"]}
    client.post("/api/calls/status-callback", json=body)
    assert log["failure_reason"] == reason
