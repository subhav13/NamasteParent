from datetime import datetime

import pytest
from sqlite_db import db_error
from fastapi import HTTPException
from piopiy.voice.exceptions import PiopiyNetworkError

from app.schemas import BusyCallbackRequest, RetryCallRequest, TimeoutMonitorRequest
from app.services import call_workers
from app.services.call_manager import (
    mark_active_retry_chain_cancelled,
    process_call_result,
    schedule_busy_callback_task,
)
from app.utils import scheduling
from app.utils.scheduling import utc_now
from conftest import OTHER_USER_ID

RETRY_PATH = "/api/calls/execute-retry"
FUTURE = "2999-01-01T03:30:00+00:00"


def logs(db):
    return db.rows("call_logs")


def trigger(client, parent):
    return client.post(f"/api/calls/trigger/{parent['id']}", json={"is_ad_hoc": True})


def retry(parent, attempt=2, failed="failed-call"):
    return RetryCallRequest(parent_id=parent["id"], attempt_number=attempt, failed_call_id=failed)


# --- manual trigger ---------------------------------------------------------


def test_trigger_dials_and_spends_one_credit(client, backend, queue, add_parent):
    parent = add_parent()
    response = trigger(client, parent)
    assert response.status_code == 200
    assert parent["ad_hoc_calls_remaining"] == 4
    call = backend.dialer.calls[0]
    assert call["to_number"] == parent["phone_number"].lstrip("+")
    assert call["agent_id"] == "agent-test"
    assert call["options"] == {"record": False, "ring_timeout_sec": 45}
    assert call["variables"] == {
        "parent_id": parent["id"],
        "log_id": response.json()["log_id"],
        "is_ad_hoc": "true",
        "attempt_count": "1",
    }
    assert [(t.path, t.delay) for t in queue] == [("/api/calls/monitor-timeout", 60)]


def test_recording_needs_explicit_consent(client, backend, queue, add_parent):
    trigger(client, add_parent(allow_audio_recording=True))
    assert backend.dialer.calls[0]["options"]["record"] is True


def test_trigger_rejections(client, backend, queue, add_parent, add_log):
    assert trigger(client, add_parent(user_id=OTHER_USER_ID)).status_code == 403
    assert trigger(client, add_parent(ad_hoc_calls_remaining=0)).status_code == 403
    busy = add_parent()
    add_log(busy, status="in-progress")
    assert trigger(client, busy).status_code == 409
    assert client.post("/api/calls/trigger/unknown", json={}).status_code == 404
    free = add_parent()
    body = {"is_ad_hoc": False}
    assert client.post(f"/api/calls/trigger/{free['id']}", json=body).status_code == 422
    assert backend.dialer.calls == []


def test_trigger_when_stopped_or_offline(client, backend, add_parent, monkeypatch):
    parent = add_parent()

    async def no_sleep(_):
        pass

    backend.voice.connected = False
    monkeypatch.setattr(call_workers.asyncio, "sleep", no_sleep)
    assert trigger(client, parent).status_code == 503
    backend.voice.connected = True
    backend.db.row("system_controls", "communications")["communications_stopped"] = True
    assert trigger(client, parent).status_code == 503
    assert parent["ad_hoc_calls_remaining"] == 5


@pytest.mark.parametrize("failure", ["dial", "insert"])
def test_trigger_failure_refunds_exactly_once(client, backend, queue, add_parent, failure):
    parent = add_parent(ad_hoc_calls_remaining=2)
    if failure == "dial":
        backend.dialer.errors.append(PiopiyNetworkError("down"))
    else:
        backend.db.fail("call_logs", "insert", db_error("XX000"))
    assert trigger(client, parent).status_code == 500
    assert parent["ad_hoc_calls_remaining"] == 2
    assert queue == []


@pytest.mark.asyncio
async def test_unanswered_manual_call_refunds_once(backend, queue, add_parent, add_log):
    parent = add_parent(ad_hoc_calls_remaining=2)
    log = add_log(parent, is_ad_hoc=True)
    payload = TimeoutMonitorRequest(call_log_id=log["id"])
    await call_workers.monitor_timeout(payload)
    await call_workers.monitor_timeout(payload)
    assert parent["ad_hoc_calls_remaining"] == 3
    assert queue == []


@pytest.mark.asyncio
async def test_monitor_leaves_a_live_call_alone(backend, queue, add_parent, add_log):
    log = add_log(add_parent(), status="in-progress", created_at="2000-01-01T00:00:00+00:00")
    result = await call_workers.monitor_timeout(TimeoutMonitorRequest(call_log_id=log["id"]))
    assert result["reason"] == "call_was_answered"
    assert log["status"] == "in-progress"


# --- retries ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_retry_dials_with_its_attempt_number(backend, queue, add_parent):
    parent = add_parent()
    result = await call_workers.execute_retry(retry(parent, attempt=3))
    assert result["status"] == "success"
    assert logs(backend.db)[0]["attempt_count"] == 3
    assert backend.dialer.calls[0]["variables"]["attempt_count"] == "3"


@pytest.mark.parametrize("status", ["pending", "in-progress", "processing"])
@pytest.mark.asyncio
async def test_retry_skips_while_another_call_is_live(
    backend, queue, add_parent, add_log, status
):
    parent = add_parent()
    add_log(parent, status=status, is_ad_hoc=True)
    result = await call_workers.execute_retry(retry(parent))
    assert result == {"status": "cancelled", "reason": "A call is already active."}
    assert backend.dialer.calls == []


@pytest.mark.asyncio
async def test_retry_skips_after_a_completed_call_today(backend, queue, add_parent, add_log):
    parent = add_parent()
    add_log(parent, status="completed", is_ad_hoc=True)
    result = await call_workers.execute_retry(retry(parent))
    assert result["reason"] == "A call has already completed today."
    assert backend.dialer.calls == []


@pytest.mark.asyncio
async def test_retry_ignores_yesterdays_completed_call(backend, queue, add_parent, add_log):
    parent = add_parent()
    add_log(parent, status="completed", created_at="2000-01-01T00:00:00+00:00")
    assert (await call_workers.execute_retry(retry(parent)))["status"] == "success"


@pytest.mark.parametrize("first_status", ["pending", "failed"])
@pytest.mark.asyncio
async def test_redelivered_retry_never_dials_twice(backend, queue, add_parent, first_status):
    parent = add_parent()
    await call_workers.execute_retry(retry(parent))
    logs(backend.db)[0]["status"] = first_status
    second = await call_workers.execute_retry(retry(parent))
    assert second["status"] in ("cancelled", "error")
    assert len(backend.dialer.calls) == 1 and len(logs(backend.db)) == 1


@pytest.mark.asyncio
async def test_retry_is_named_after_the_failed_call(backend, queue, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="failed")
    await process_call_result(parent["id"], "failed", log["id"], attempt_count=1)
    assert queue[0].key == f"retry-{log['id']}"
    assert queue[0].payload == {
        "parent_id": parent["id"],
        "attempt_number": 2,
        "failed_call_id": log["id"],
    }
    assert queue[0].delay == 720


@pytest.mark.asyncio
async def test_transient_retry_dial_failure_continues_the_chain(backend, queue, add_parent):
    parent = add_parent()
    backend.dialer.errors.append(PiopiyNetworkError("down"))
    assert (await call_workers.execute_retry(retry(parent, attempt=2)))["status"] == "error"
    assert [(t.path, t.payload["attempt_number"]) for t in queue] == [(RETRY_PATH, 3)]


@pytest.mark.asyncio
async def test_retry_gates(backend, queue, add_parent, monkeypatch):
    for parent in (add_parent(is_active=False), add_parent(paused_until=FUTURE)):
        assert (await call_workers.execute_retry(retry(parent)))["status"] == "error"
    monkeypatch.setattr(call_workers, "within_calling_hours", lambda tz: False)
    assert (await call_workers.execute_retry(retry(add_parent())))["status"] == "cancelled"
    assert backend.dialer.calls == []


@pytest.mark.asyncio
async def test_retry_offline_is_retryable(backend, add_parent):
    backend.voice.connected = False
    with pytest.raises(HTTPException) as error:
        await call_workers.execute_retry(retry(add_parent()))
    assert error.value.status_code == 503


@pytest.mark.parametrize(
    "error", [db_error("23503"), db_error("22P02"), ValueError("Parent not found.")]
)
@pytest.mark.parametrize("op", [("parents", "select"), ("call_logs", "insert")])
def test_foreign_environment_tasks_are_acknowledged(client, backend, add_parent, error, op):
    parent = add_parent()
    backend.db.fail(*op, error)
    response = client.post(
        RETRY_PATH,
        json={"parent_id": parent["id"], "attempt_number": 2},
        headers={"X-Cron-Secret": "test-cron-secret"},
    )
    assert response.status_code == 200
    assert backend.dialer.calls == []


@pytest.mark.asyncio
async def test_retry_transient_database_error_is_retryable(backend, add_parent):
    parent = add_parent()
    backend.db.fail("call_logs", "insert", db_error("XX000"))
    with pytest.raises(HTTPException) as error:
        await call_workers.execute_retry(retry(parent))
    assert error.value.status_code == 500


@pytest.mark.asyncio
async def test_rescheduling_cancels_the_chain(backend, queue, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="failed", attempt_count=1)
    await mark_active_retry_chain_cancelled(parent["id"])
    assert (await call_workers.execute_retry(retry(parent)))["status"] == "cancelled"
    await process_call_result(parent["id"], "failed", log["id"], attempt_count=1)
    assert queue == [] and backend.dialer.calls == []


@pytest.mark.asyncio
async def test_fifth_failure_ends_the_chain(backend, queue, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="failed", attempt_count=5)
    await process_call_result(parent["id"], "failed", log["id"], attempt_count=5)
    assert queue == []
    assert log["summary"] == "Could not reach Asha after 5 attempts."
    assert parent["next_call_at"] > utc_now().isoformat()


# --- busy callbacks ---------------------------------------------------------


def callback(parent, **values):
    return BusyCallbackRequest(
        parent_id=parent["id"], delay_minutes=30, reason="busy", **values
    )


@pytest.mark.asyncio
async def test_busy_callback_task_names_are_deterministic(backend, queue, add_parent):
    parent = add_parent()
    for delay in (30, 30, 45):
        await schedule_busy_callback_task(parent["id"], delay, originating_call_id="origin")
    assert queue[0].key == queue[1].key != queue[2].key
    assert queue[0].delay == 1800


@pytest.mark.asyncio
async def test_busy_callback_guards(backend, queue, add_parent, add_log):
    active = add_parent()
    add_log(active, status="processing")
    done = add_parent()
    origin = add_log(done, status="failed", created_at="2030-01-01T05:00:00+00:00")
    add_log(done, status="completed", created_at="2030-01-01T06:00:00+00:00")
    later = add_parent(next_call_at=FUTURE)
    for payload in (
        callback(active),
        callback(done, originating_call_id=origin["id"]),
        callback(later),
        callback(add_parent(is_active=False)),
        callback(add_parent(paused_until=FUTURE)),
    ):
        assert (await call_workers.execute_busy_callback(payload))["status"] == "error"
    assert backend.dialer.calls == []


@pytest.mark.asyncio
async def test_busy_callback_dials(backend, queue, add_parent, add_log):
    parent = add_parent(next_call_at=FUTURE)
    add_log(parent, status="failed", extracted_data={"dynamic_reschedule": {"delay_minutes": 30}})
    result = await call_workers.execute_busy_callback(callback(parent))
    assert result["status"] == "success"
    assert backend.dialer.calls[0]["variables"]["attempt_count"] == "1"


@pytest.mark.asyncio
async def test_failed_manual_callback_is_refunded_once(backend, queue, add_parent):
    parent = add_parent(ad_hoc_calls_remaining=2)
    backend.dialer.errors.append(PiopiyNetworkError("down"))
    result = await call_workers.execute_busy_callback(callback(parent, is_ad_hoc=True))
    assert result["status"] == "error"
    assert parent["ad_hoc_calls_remaining"] == 3


# --- provider webhooks ------------------------------------------------------


def webhook(client, parent, log, status, **extra):
    body = {"status": status, "variables": {"parent_id": parent["id"], "log_id": log["id"]}}
    return client.post("/api/calls/status-callback", json=body | extra)


def test_failure_webhook_retries_once(client, queue, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent)
    assert webhook(client, parent, log, "no-answer").json() == {"status": "ok"}
    assert webhook(client, parent, log, "no-answer").json()["reason"] == "already_finalized"
    assert log["status"] == "failed" and len(queue) == 1


def test_webhook_ignores_what_it_cannot_match(client, backend, queue, add_parent, add_log):
    parent, other = add_parent(), add_parent()
    log = add_log(parent)
    assert webhook(client, other, log, "failed").status_code == 403
    assert webhook(client, parent, log, "ringing").json()["reason"] == "non_terminal_status"
    assert webhook(client, parent, log, "weird").json()["reason"] == "unknown_status"
    stranger = webhook(client, {"id": "elsewhere"}, log, "failed")
    assert stranger.status_code == 200 and stranger.json()["status"] == "ignored"
    backend.db.fail("parents", "select", db_error("23503"))
    assert webhook(client, parent, log, "failed").json()["status"] == "ignored"
    assert log["status"] == "pending" and queue == []


@pytest.mark.parametrize("status", ["in-progress", "processing", "completed", "failed"])
def test_completed_webhook_only_stores_the_recording(client, queue, add_parent, add_log, status):
    parent = add_parent(allow_audio_recording=True)
    log = add_log(parent, status=status)
    url = "https://api.piopiy.com/play/org/file.mp3"
    assert webhook(client, parent, log, "completed", recording_url=url).status_code == 200
    assert (log["status"], log["recording_url"]) == (status, url)
    assert queue == []


def test_completed_webhook_on_a_ringing_call_is_unanswered(client, queue, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent)
    webhook(client, parent, log, "completed")
    assert log["status"] == "failed" and len(queue) == 1


def test_unconsented_recording_is_deleted_not_stored(
    client, queue, add_parent, add_log, monkeypatch
):
    deleted = []
    monkeypatch.setattr(
        "app.services.provider_status.delete_recording", lambda url: deleted.append(url) or True
    )
    parent = add_parent(allow_audio_recording=False)
    log = add_log(parent, status="completed")
    webhook(client, parent, log, "completed", org_id="org", filename="a.mp3")
    assert deleted == ["https://api.piopiy.com/play/org/a.mp3"]
    assert log["recording_url"] is None


# --- manual calls keep to calling hours --------------------------------------


@pytest.mark.parametrize(
    "utc,local,allowed",
    [
        ("21:30", "3:00 AM", False),
        ("01:29", "6:59 AM", False),
        ("01:30", "7:00 AM", True),
        ("18:29", "11:59 PM", True),
        ("18:30", "12:00 AM", False),
    ],
)
def test_manual_call_respects_the_parents_clock(
    client, backend, queue, add_parent, monkeypatch, utc, local, allowed
):
    now = datetime.fromisoformat(f"2030-03-11T{utc}:00+00:00")
    monkeypatch.setattr(call_workers, "utc_now", lambda: now)
    monkeypatch.setattr(call_workers, "within_calling_hours", scheduling.within_calling_hours)
    parent = add_parent()  # in India, five and a half hours ahead of UTC
    response = client.post(f"/api/calls/trigger/{parent['id']}")
    if allowed:
        assert response.status_code == 200 and len(backend.dialer.calls) == 1
        return
    assert response.status_code == 400
    assert f"It is {local} for Asha" in response.json()["detail"]
    # Refused before anything was spent, recorded or dialled.
    assert parent["ad_hoc_calls_remaining"] == 5
    assert backend.db.rows("call_logs") == [] and backend.dialer.calls == []
