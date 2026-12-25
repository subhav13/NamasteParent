import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlite_db import db_error
from fastapi import HTTPException
from piopiy.voice.exceptions import PiopiyAPIError, PiopiyNetworkError

from app.schemas import BusyCallbackRequest, RetryCallRequest, TimeoutMonitorRequest
from app.services import call_manager, call_workers, local_scheduler, post_call
from app.services.due_calls import run_due_calls
from app.utils.scheduling import calculate_next_call, utc_now

NOW = datetime(2030, 3, 12, 3, 31, tzinfo=timezone.utc)  # 09:01 in India
DUE = "2030-03-12T03:30:00+00:00"


def ago(**delta):
    return (utc_now() - timedelta(**delta)).isoformat()


async def drain():
    async with asyncio.timeout(10):
        while local_scheduler._timers:
            await asyncio.sleep(0.01)


@pytest.fixture
def instant(monkeypatch):
    """Run the real scheduler with every delay collapsed to zero."""
    real = local_scheduler.schedule
    delays = []

    def schedule(path, payload, delay_seconds, key):
        delays.append((path.rsplit("/", 1)[1], delay_seconds))
        return real(path, payload, 0, key)

    monkeypatch.setattr(local_scheduler, "schedule", schedule)
    return delays


# --- which calls are due ----------------------------------------------------


@pytest.mark.asyncio
async def test_due_call_is_placed(backend, queue, add_parent):
    add_parent(next_call_at=DUE)
    assert (await run_due_calls(NOW))["triggered"] == 1
    assert backend.db.rows("call_logs")[0]["attempt_count"] == 1
    assert queue[0].path == "/api/calls/monitor-timeout"


@pytest.mark.parametrize(
    "values",
    [
        {"next_call_at": "2030-03-12T04:00:00+00:00"},
        {"next_call_at": DUE, "paused_until": "2030-04-01T00:00:00+00:00"},
        {"next_call_at": DUE, "is_active": False},
        {"daily_call_time": "09:02"},
    ],
)
@pytest.mark.asyncio
async def test_call_not_due(backend, queue, add_parent, values):
    add_parent(**values)
    assert (await run_due_calls(NOW))["triggered"] == 0


@pytest.mark.asyncio
async def test_daily_time_fallback_respects_calling_hours(backend, queue, add_parent):
    add_parent(daily_call_time="09:01")
    add_parent(daily_call_time="06:00")
    assert (await run_due_calls(NOW))["triggered"] == 1
    early = datetime(2030, 3, 12, 0, 30, tzinfo=timezone.utc)  # 06:00 in India
    assert (await run_due_calls(early))["triggered"] == 0


@pytest.mark.parametrize(
    "stale,now",
    [
        ("2030-03-10T03:30:00+00:00", NOW),  # a missed day
        (DUE, datetime(2030, 3, 12, 20, 0, tzinfo=timezone.utc)),  # 01:30 local
    ],
)
@pytest.mark.asyncio
async def test_stale_schedule_advances_without_calling(backend, queue, add_parent, stale, now):
    parent = add_parent(next_call_at=stale)
    assert (await run_due_calls(now))["triggered"] == 0
    assert parent["next_call_at"] > stale


@pytest.mark.parametrize(
    "status,next_call,expected",
    [
        ("completed", "2030-03-12T03:30:00+00:00", 0),
        ("in-progress", "2030-03-12T03:30:00+00:00", 0),
        ("failed", "2030-03-12T02:00:00+00:00", 0),
        ("failed", DUE, 1),  # rescheduled after the unanswered call
        ("completed", DUE, 0),
    ],
)
@pytest.mark.asyncio
async def test_already_called_today(
    backend, queue, add_parent, add_log, status, next_call, expected
):
    parent = add_parent(next_call_at=next_call)
    add_log(parent, status=status, created_at="2030-03-12T03:00:00+00:00")
    assert (await run_due_calls(NOW))["triggered"] == expected


@pytest.mark.asyncio
async def test_sweep_respects_stop_and_offline_agent(backend, queue, add_parent):
    add_parent(next_call_at=DUE)
    backend.voice.connected = False
    assert (await run_due_calls(NOW))["status"] == "error"
    backend.voice.connected = True
    backend.db.row("system_controls", "communications")["communications_stopped"] = True
    assert (await run_due_calls(NOW))["triggered"] == 0
    assert backend.dialer.calls == []


@pytest.mark.parametrize(
    "error,retries",
    [
        (PiopiyNetworkError("down"), 1),
        (PiopiyAPIError("busy", status_code=503), 1),
        (PiopiyAPIError("bad number", status_code=400), 0),
        (ValueError("bad configuration"), 0),
    ],
)
@pytest.mark.asyncio
async def test_scheduled_dial_failure(backend, queue, add_parent, error, retries):
    add_parent(next_call_at=DUE)
    backend.dialer.errors.append(error)
    assert (await run_due_calls(NOW))["triggered"] == 0
    assert backend.db.rows("call_logs")[0]["status"] == "failed"
    assert [t.payload["attempt_number"] for t in queue] == [2] * retries


@pytest.mark.parametrize("broken", [("call_logs", "update"), ("call_logs", "insert")])
@pytest.mark.asyncio
async def test_one_parents_failure_does_not_stop_the_sweep(backend, queue, add_parent, broken):
    add_parent(next_call_at=DUE)
    add_parent(next_call_at=DUE)
    if broken == ("call_logs", "update"):  # closing the failed dial also fails
        backend.dialer.errors.append(PiopiyNetworkError("down"))
    backend.db.fail(*broken, db_error("XX000"))
    assert (await run_due_calls(NOW))["triggered"] == 1


@pytest.mark.asyncio
async def test_stale_update_failure_does_not_stop_the_sweep(backend, queue, add_parent):
    add_parent(next_call_at="2030-03-10T03:30:00+00:00")
    add_parent(next_call_at=DUE)
    backend.db.fail("parents", "update", db_error("XX000"))
    assert (await run_due_calls(NOW))["triggered"] == 1


# --- next call time ---------------------------------------------------------


@pytest.mark.parametrize(
    "now,expected",
    [
        ("2030-03-12T03:00:00+00:00", "2030-03-12T03:30:00+00:00"),
        ("2030-03-12T03:30:40+00:00", "2030-03-12T03:30:00+00:00"),
        ("2030-03-12T03:31:00+00:00", "2030-03-13T03:30:00+00:00"),
    ],
)
def test_next_call(now, expected):
    result = calculate_next_call("daily", "09:00", "Asia/Kolkata", datetime.fromisoformat(now))
    assert result == datetime.fromisoformat(expected)


def test_next_call_keeps_wall_clock_time_across_dst():
    before = datetime(2030, 3, 9, 20, 0, tzinfo=timezone.utc)  # US clocks jump on 10 March
    first = calculate_next_call("daily", "09:00", "America/New_York", before)
    assert (first.hour, first.utcoffset()) == (9, timedelta(hours=-4))
    gap = calculate_next_call("daily", "02:30", "America/New_York", before)
    assert (gap.day, gap.hour, gap.minute) == (10, 3, 30)


def test_next_call_bad_input():
    assert calculate_next_call("daily", "nope", "Asia/Kolkata") is None
    assert calculate_next_call("daily", "09:00", "Not/AZone").utcoffset() == timedelta(0)


# --- local scheduler --------------------------------------------------------


@pytest.mark.asyncio
async def test_unanswered_scheduled_call_is_retried_up_to_five_times(
    backend, instant, add_parent
):
    parent = add_parent(next_call_at=DUE)
    await run_due_calls(NOW)
    await drain()
    calls = backend.db.rows("call_logs")
    assert [c["attempt_count"] for c in calls] == [1, 2, 3, 4, 5]
    assert {c["status"] for c in calls} == {"failed"}
    assert len(backend.dialer.calls) == 5
    assert instant[:2] == [("monitor-timeout", 60), ("execute-retry", 720)]
    assert calls[-1]["summary"] == f"Could not reach {parent['name']} after 5 attempts."


@pytest.mark.asyncio
async def test_pending_key_is_not_scheduled_twice(backend):
    args = ("/api/calls/monitor-timeout", {"call_log_id": "x"}, 60, "same")
    assert local_scheduler.schedule(*args) and local_scheduler.schedule(*args)
    assert len(local_scheduler._timers) == 1
    assert not local_scheduler.schedule("/api/unknown", {}, 0, "other")
    await local_scheduler.shutdown()
    assert local_scheduler._timers == {}


@pytest.mark.parametrize(
    "errors,attempts",
    [
        ([HTTPException(503), RuntimeError()], 3),
        ([HTTPException(400)], 1),
        ([RuntimeError()] * 9, 4),
    ],
)
@pytest.mark.asyncio
async def test_worker_backoff(backend, monkeypatch, errors, attempts):
    seen = []

    async def worker(payload: TimeoutMonitorRequest):
        seen.append(payload)
        if errors:
            raise errors.pop(0)

    monkeypatch.setattr(call_workers, "monitor_timeout", worker)
    monkeypatch.setattr(local_scheduler, "RETRY_BACKOFF_SECONDS", (0, 0, 0))
    local_scheduler.schedule("/api/calls/monitor-timeout", {"call_log_id": "x"}, 0, "k")
    await drain()
    assert len(seen) == attempts


@pytest.mark.asyncio
async def test_recovery_sweep(backend, queue, add_parent, add_log):
    parent = add_parent(ad_hoc_calls_remaining=1)
    lost = add_log(parent, created_at=ago(minutes=4))
    fresh = add_log(parent, created_at=ago(minutes=1))
    talking = add_log(parent, status="in-progress", created_at=ago(minutes=20))
    hung = add_log(parent, status="processing", created_at=ago(minutes=40))
    old = add_log(parent, created_at=ago(hours=5))
    manual = add_log(parent, is_ad_hoc=True, created_at=ago(hours=5))
    ancient = add_log(parent, created_at=ago(hours=30))
    assert await call_workers.recover_stuck_calls() == 4
    assert [x["status"] for x in (lost, hung, old, manual)] == ["failed"] * 4
    assert (fresh["status"], talking["status"], ancient["status"]) == (
        "pending",
        "in-progress",
        "pending",
    )
    assert len(queue) == 2  # the old scheduled call starts no late retry chain
    assert parent["ad_hoc_calls_remaining"] == 2


@pytest.mark.parametrize(
    "values,outcome,retries",
    [
        ({"transcript": "User: haan maine nashta kar liya"}, "completed", 0),
        ({"transcript": "User: ji", "extracted_data": {"mood": "Good"}}, "completed", 0),
        ({"transcript": "User: ji"}, "failed", 1),
        (
            {
                "transcript": "User: baad mein call karna please",
                "extracted_data": {"dynamic_reschedule": {"delay_minutes": 30}},
            },
            "failed",
            1,
        ),
    ],
)
@pytest.mark.asyncio
async def test_recovering_a_call_that_was_never_saved(
    backend, queue, add_parent, add_log, values, outcome, retries
):
    log = add_log(add_parent(), status="processing", created_at=ago(minutes=40), **values)
    assert await call_workers.recover_stuck_calls() == 1
    assert (log["status"], len(queue)) == (outcome, retries)


@pytest.mark.asyncio
async def test_one_bad_row_does_not_stop_recovery(backend, queue, add_parent, add_log):
    parent = add_parent()
    first = add_log(parent, created_at=ago(minutes=10))
    second = add_log(parent, created_at=ago(minutes=10))
    backend.db.fail("call_logs", "update", db_error("XX000"), times=3)
    assert await call_workers.recover_stuck_calls() == 1
    assert [first["status"], second["status"]] == ["pending", "failed"]


@pytest.mark.asyncio
async def test_timeout_check_asks_to_be_redelivered_after_a_database_error(backend, queue):
    backend.db.fail("call_logs", "select", db_error("XX000"))
    with pytest.raises(HTTPException) as failure:
        await call_workers.monitor_timeout(TimeoutMonitorRequest(call_log_id="x"))
    assert failure.value.status_code == 500
    backend.db.fail("call_logs", "select", db_error("22P02"))  # not an id at all
    assert (await call_workers.monitor_timeout(TimeoutMonitorRequest(call_log_id="x")))[
        "status"
    ] == "error"


def test_cron_sweep_closes_stuck_calls(client, queue, add_parent, add_log):
    log = add_log(add_parent(), created_at=ago(minutes=40))
    response = client.post(
        "/api/cron/trigger-daily-calls", headers={"X-Cron-Secret": "test-cron-secret"}
    )
    assert response.status_code == 200
    assert log["status"] == "failed"


@pytest.mark.asyncio
async def test_tick_refills_manual_calls_once_a_month(backend, queue, add_parent):
    parent = add_parent(ad_hoc_calls_remaining=0, ad_hoc_reset_month="2020-01")
    await local_scheduler.tick()
    assert parent["ad_hoc_calls_remaining"] == 5
    parent["ad_hoc_calls_remaining"] = 2
    await local_scheduler.tick()
    assert parent["ad_hoc_calls_remaining"] == 2


@pytest.mark.asyncio
async def test_tick_survives_a_failing_job(backend, queue, add_parent):
    backend.db.fail("call_logs", "select", db_error("XX000"))
    await local_scheduler.tick()


# --- follow-ups survive a restart ---------------------------------------------


@pytest.fixture
def follow_ups_now(monkeypatch):
    """Run retries and call backs at once, but leave each new call ringing."""
    real = local_scheduler.schedule
    delays = []

    def schedule(path, payload, delay_seconds, key):
        delays.append((path.rsplit("/", 1)[1], delay_seconds))
        if path.endswith("monitor-timeout"):
            return True
        return real(path, payload, 0, key)

    monkeypatch.setattr(local_scheduler, "schedule", schedule)
    return delays


async def restart():
    """What a restart does to the scheduler: every timer is gone."""
    await local_scheduler.shutdown()


@pytest.mark.asyncio
async def test_a_waiting_retry_survives_a_restart(backend, add_parent):
    add_parent(next_call_at=DUE)
    await run_due_calls(NOW)
    first = backend.db.rows("call_logs")[0]
    await call_workers.monitor_timeout(TimeoutMonitorRequest(call_log_id=first["id"]))
    due = first["next_retry_at"]
    assert due and first["status"] == "failed"

    await restart()
    assert await call_manager.resume_follow_ups() == 1
    assert await call_manager.resume_follow_ups() == 1
    assert list(local_scheduler._timers) == [f"retry-{first['id']}"]  # armed once
    await restart()


@pytest.mark.parametrize("origin", ["retry", "callback"])
@pytest.mark.asyncio
async def test_an_overdue_follow_up_is_placed_once(
    backend, follow_ups_now, add_parent, add_log, origin
):
    parent = add_parent()
    extracted = None
    if origin == "callback":
        extracted = {"dynamic_reschedule": {"delay_minutes": 30, "reason": "busy"}}
    first = add_log(
        parent,
        status="failed",
        next_retry_at=ago(minutes=20),
        extracted_data=extracted,
        created_at=ago(minutes=32),
    )
    await local_scheduler.tick()
    await drain()
    await local_scheduler.tick()
    await drain()
    assert len(backend.dialer.calls) == 1
    assert first["next_retry_at"] is None
    assert await call_manager.resume_follow_ups() == 0


@pytest.mark.asyncio
async def test_a_follow_up_waits_for_the_voice_agent(backend, instant, add_parent, add_log):
    first = add_log(add_parent(), status="failed", next_retry_at=ago(minutes=1))
    backend.voice.connected = False
    await call_manager.resume_follow_ups()
    await asyncio.sleep(0.05)
    assert first["next_retry_at"] and backend.dialer.calls == []
    await restart()


@pytest.mark.asyncio
async def test_a_follow_up_that_is_far_too_late_is_left(backend, queue, add_parent, add_log):
    add_log(add_parent(), status="failed", next_retry_at=ago(hours=4))
    assert await call_manager.resume_follow_ups() == 0
    assert queue == []


@pytest.mark.asyncio
async def test_a_call_back_is_not_placed_at_night(backend, queue, add_parent, monkeypatch):
    monkeypatch.setattr(call_workers, "within_calling_hours", lambda tz: False)
    parent = add_parent()
    response = await call_workers.execute_busy_callback(
        BusyCallbackRequest(parent_id=parent["id"], delay_minutes=30, reason="busy")
    )
    assert response["status"] == "cancelled" and backend.dialer.calls == []


@pytest.mark.asyncio
async def test_busy_parent_is_called_back_without_cloud_tasks(
    backend, follow_ups_now, add_parent, monkeypatch
):
    """A scheduled call, "call me later", and the call back, all on the local scheduler."""
    parent = add_parent(next_call_at=DUE)
    await run_due_calls(NOW)
    first = backend.db.rows("call_logs")[0]
    first["status"] = "in-progress"  # the parent picked up
    # The call back is queued before this call is closed. A real one is minutes away, so it is
    # held here until the call is closed: at no delay at all it could overtake and be dropped.
    held, run_now = [], local_scheduler.schedule
    monkeypatch.setattr(local_scheduler, "schedule", lambda *task: held.append(task) or True)
    await post_call.finalize_call(
        first["id"],
        dict(parent),
        "User: abhi busy hoon, baad mein",
        accepted_metrics={},
        dynamic_reschedule={"delay_minutes": 30, "reason": "busy"},
        voicemail=False,
    )
    assert first["status"] == "failed"
    for task in held:
        run_now(*task)
    assert ("execute-busy-callback", 30 * 60) in follow_ups_now
    await drain()
    assert len(backend.dialer.calls) == 2
    assert first["next_retry_at"] is None



# --- retries after a call that broke down on our side ------------------------


async def _end(backend, parent, log, outcome):
    """Finish a ringing call the way `outcome` says."""
    if outcome == "model failed":  # answered, spoke, and our model never replied
        log["status"] = "in-progress"
        await post_call.finalize_call(
            log["id"],
            dict(parent),
            "Assistant: Namaste\nUser: haan main theek hoon beta",
            accepted_metrics={},
            dynamic_reschedule=None,
            voicemail=False,
            assistant_failed=True,
        )
    elif outcome == "no voice":  # answered, and heard nothing
        log["status"] = "in-progress"
        await post_call.abort_call(log["id"], parent["id"], "voice_session_failed")
    elif outcome == "not picked up":
        await call_workers.monitor_timeout(TimeoutMonitorRequest(call_log_id=log["id"]))


async def _run_chain(backend, queue, parent, add_log, outcomes) -> int:
    """Play out a day's retry chain. Returns how many attempts were made."""
    log = add_log(parent)
    await _end(backend, parent, log, outcomes[0])
    attempts, retries = 1, 0
    for outcome in [*outcomes[1:], None]:
        due = [t for t in queue if t.path.endswith("execute-retry")]
        if len(due) == retries:
            return attempts
        retries = len(due)
        if outcome == "never dialled":
            backend.dialer.errors.append(PiopiyNetworkError("unreachable"))
        await call_workers.execute_retry(RetryCallRequest(**due[-1].payload))
        attempts += 1
        log = backend.db.rows("call_logs")[-1]
        await _end(backend, parent, log, outcome)
    return attempts


@pytest.mark.parametrize(
    "outcomes,attempts",
    [
        (["model failed"] * 5, 2),
        (["no voice"] * 5, 2),
        (["model failed"] + ["not picked up"] * 4, 2),
        (["not picked up"] * 2 + ["model failed"] + ["not picked up"] * 2, 4),
        (["not picked up"] * 5, 5),
        (["not picked up"] * 4 + ["model failed"], 5),
        (["not picked up"] + ["never dialled"] * 4, 5),
        (["model failed", "never dialled", "not picked up", "not picked up", "not picked up"], 3),
    ],
)
@pytest.mark.asyncio
async def test_a_parent_who_answered_a_broken_call_is_rung_only_once_more(
    backend, queue, add_parent, add_log, outcomes, attempts
):
    parent = add_parent()
    assert await _run_chain(backend, queue, parent, add_log, outcomes) == attempts


@pytest.mark.asyncio
async def test_giving_up_waits_for_the_next_scheduled_call(backend, queue, add_parent, add_log):
    parent = add_parent()
    await _run_chain(backend, queue, parent, add_log, ["model failed"] * 5)
    last = backend.db.rows("call_logs")[-1]
    assert last["next_retry_at"] is None and "Not trying again today" in last["summary"]
    assert parent["next_call_at"] > utc_now().isoformat()
    # The next chain starts fresh.
    queue.clear()
    assert await _run_chain(backend, queue, parent, add_log, ["not picked up"] * 5) == 5


LOST = db_error(None, "D1 could not be reached (ReadTimeout).")


@pytest.mark.asyncio
async def test_a_lost_answer_still_queues_the_retry(backend, queue, add_parent, add_log):
    log = add_log(add_parent())
    payload = TimeoutMonitorRequest(call_log_id=log["id"])
    backend.db.lose_response("call_logs", "update", LOST)
    result = await call_workers.monitor_timeout(payload)
    assert result["reason"] == "marked_failed_and_processed"
    assert (log["status"], log["failure_reason"]) == ("failed", "not_answered")
    await call_workers.monitor_timeout(payload)  # delivered again
    assert [t.path for t in queue] == ["/api/calls/execute-retry"] and not backend.db.lost


@pytest.mark.parametrize("lost", [True, False])
@pytest.mark.asyncio
async def test_a_manual_call_is_refunded_once(backend, queue, add_parent, add_log, lost):
    parent = add_parent(ad_hoc_calls_remaining=2)
    log = add_log(parent, is_ad_hoc=True)
    if lost:
        backend.db.lose_response("call_logs", "update", LOST)
    won = await asyncio.gather(
        *(
            call_manager.fail_call_once(log["id"], {"summary": "x"}, reason="not_answered")
            for _ in range(8)
        )
    )
    assert sum(won) == 1 and parent["ad_hoc_calls_remaining"] == 3
    assert queue == [] and not backend.db.lost


def test_a_lost_answer_after_a_failed_dial_still_refunds(backend, client, add_parent):
    parent = add_parent(ad_hoc_calls_remaining=2)
    backend.dialer.errors.append(RuntimeError("provider down"))
    backend.db.lose_response("call_logs", "update", LOST)
    assert client.post(f"/api/calls/trigger/{parent['id']}").status_code == 500
    assert parent["ad_hoc_calls_remaining"] == 2 and not backend.db.lost


@pytest.mark.asyncio
async def test_closing_a_call_keeps_what_it_learnt(backend, queue, add_parent, add_log):
    log = add_log(add_parent(), extracted_data={"breakfast_items": ["poha"]})
    assert await call_manager.fail_call_once(log["id"], {}, reason="too_short")
    stored = log["extracted_data"]
    assert stored["breakfast_items"] == ["poha"] and stored[call_manager.CLOSED_BY_KEY]
