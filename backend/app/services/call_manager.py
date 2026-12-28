"""Retry chain, busy callbacks, ring timeout and the outcome of failed calls."""

import hashlib
import time
import uuid
from datetime import timedelta
from typing import Any

from app import database
from app.logger import logger
from app.services import local_scheduler
from app.services.piopiy_calls import place_parent_call
from app.services.task_queue import enqueue
from app.utils.scheduling import calculate_next_call, parse_iso, utc_now
from config import settings

MAX_ATTEMPTS = 5
RETRY_DELAY_SECONDS = 12 * 60
RING_TIMEOUT_CHECK_SECONDS = 60
AD_HOC_MONTHLY_LIMIT = 5
ACTIVE_STATUSES = ("pending", "in-progress", "processing")
# Five retries 12 minutes apart take about an hour; the margin covers slow workers.
RETRY_CHAIN_MAX_AGE = timedelta(hours=3)
RETRY_CHAIN_CANCELLED_KEY = "retry_chain_cancelled"
CLOSED_BY_KEY = "closed_by"  # which attempt marked a call failed

# Why a call failed, stored with it: the dashboard must not blame the parent for our faults.
NOT_ANSWERED = "not_answered"
TOO_SHORT = "too_short"
PARENT_BUSY = "parent_busy"
SYSTEM_ERROR = "system_error"  # our fault, and the call never got as far as the parent
CALL_DROPPED = "call_dropped"  # our fault, with the parent on the line


class CallNotAllowed(ValueError):
    """A guard on outgoing calls said no. Trying again will not help."""


def number_allowed(number: str) -> bool:
    return number.startswith(settings.allowed_phone_prefixes)


async def calls_in_last_day(user_id: str) -> int:
    """Call records across all of a user's family members, removed ones included."""
    parents = await database.execute(
        database.table("parents").select("id").eq("user_id", user_id)
    )
    if not parents.data:
        return 0
    logs = await database.execute(
        database.table("call_logs")
        .select("id")
        .in_("parent_id", [p["id"] for p in parents.data])
        .gte("created_at", (utc_now() - timedelta(days=1)).isoformat())
        .limit(settings.MAX_DAILY_CALLS_PER_USER + 1)
    )
    return len(logs.data or [])


# A follow-up is a later call: a retry, or the call back a busy parent asked for. When it is due
# is stored on the call that led to it, so a restart cannot lose it.
Task = tuple[str, dict[str, Any], str | None]  # worker path, payload, name


def _retry_task(parent_id: str, attempt_number: int, failed_call_id: str | None) -> Task:
    payload = {
        "parent_id": parent_id,
        "attempt_number": attempt_number,
        "failed_call_id": failed_call_id,
    }
    name = f"retry-{failed_call_id}" if failed_call_id else None
    return "/api/calls/execute-retry", payload, name


def _callback_task(
    parent_id: str,
    delay_minutes: int,
    reason: str,
    is_ad_hoc: bool,
    originating_call_id: str | None,
) -> Task:
    # Deterministic per originating call, so repeated triggers queue one callback while a
    # corrected delay still gets its own task.
    if originating_call_id:
        seed = f"{parent_id}-{originating_call_id}-{delay_minutes}"
    else:
        seed = f"{parent_id}-{int(time.time() // 3600)}"
    payload = {
        "parent_id": parent_id,
        "delay_minutes": delay_minutes,
        "reason": reason,
        "is_ad_hoc": is_ad_hoc,
        "originating_call_id": originating_call_id,
    }
    name = f"busy-{hashlib.sha256(seed.encode()).hexdigest()[:32]}"
    return "/api/calls/execute-busy-callback", payload, name


async def set_follow_up(call_id: str, due_in_seconds: float | None, *, failed_only: bool = False) -> bool:
    """Store when this call's follow-up is due, or that nothing is waiting (None)."""
    due = None
    if due_in_seconds is not None:
        due = (utc_now() + timedelta(seconds=due_in_seconds)).isoformat()
    try:
        def write():
            query = database.table("call_logs").update({"next_retry_at": due}).eq("id", call_id)
            return database.execute(query.eq("status", "failed") if failed_only else query)

        saved = await database.with_retries(write)
        return bool(saved.data) or not failed_only
    except Exception as e:
        logger.error(f"[CallManager] Could not record the follow-up ({type(e).__name__}).")
        return True  # The queue can still deliver. The worker rechecks the origin.


async def _queue_follow_up(task: Task, delay_seconds: int, origin_id: str | None) -> bool:
    path, payload, name = task
    if origin_id:  # stored first: a crash between the two leaves something to resume
        if not await set_follow_up(origin_id, delay_seconds, failed_only="failed_call_id" in payload):
            return False
    queued = await enqueue(path, payload, delay_seconds, dedup_name=name)
    if origin_id and not queued:
        await set_follow_up(origin_id, None)
    return queued


async def schedule_call_retry(
    parent_id: str, attempt_number: int, failed_call_id: str | None = None
) -> bool:
    return await _queue_follow_up(
        _retry_task(parent_id, attempt_number, failed_call_id),
        RETRY_DELAY_SECONDS,
        failed_call_id,
    )


async def schedule_busy_callback_task(
    parent_id: str,
    delay_minutes: int,
    reason: str = "busy_callback",
    is_ad_hoc: bool = False,
    originating_call_id: str | None = None,
) -> bool:
    return await _queue_follow_up(
        _callback_task(parent_id, delay_minutes, reason, is_ad_hoc, originating_call_id),
        delay_minutes * 60,
        originating_call_id,
    )


async def resume_follow_ups() -> int:
    """Start a timer for every stored follow-up that has none, as after a restart.

    Only for the local scheduler; Cloud Tasks keeps its own queue. Returns how many are waiting.
    """
    now = utc_now()
    response = await database.execute(
        database.table("call_logs")
        .select("id, parent_id, attempt_count, is_ad_hoc, extracted_data, next_retry_at")
        .eq("status", "failed")
        .gte("next_retry_at", (now - RETRY_CHAIN_MAX_AGE).isoformat())  # too late is too late
    )
    for log in response.data or []:
        reschedule = (log.get("extracted_data") or {}).get("dynamic_reschedule")
        if reschedule:
            task = _callback_task(
                log["parent_id"],
                reschedule.get("delay_minutes", 30),
                reschedule.get("reason", "busy_callback"),
                bool(log.get("is_ad_hoc")),
                log["id"],
            )
        else:
            task = _retry_task(log["parent_id"], (log.get("attempt_count") or 1) + 1, log["id"])
        path, payload, name = task
        delay = max(0.0, (parse_iso(log["next_retry_at"]) - now).total_seconds())
        local_scheduler.schedule(path, payload, delay, name)  # a no-op if already waiting
    return len(response.data or [])


async def schedule_timeout_monitor(
    call_log_id: str, delay_seconds: int = RING_TIMEOUT_CHECK_SECONDS
) -> bool:
    return await enqueue(
        "/api/calls/monitor-timeout",
        {"call_log_id": call_log_id},
        delay_seconds,
        dedup_name=f"timeout-{call_log_id}",
    )


async def dial(
    parent: dict[str, Any], log_id: str, *, is_ad_hoc: bool, attempt_count: int,
    retry_origin: str | None = None,
) -> None:
    """Place a call whose pending log exists, then watch for an unanswered ring.

    Every outgoing call goes through here, so this is where the guards are.
    """
    if not number_allowed(parent["phone_number"]):
        raise CallNotAllowed("This number is outside ALLOWED_PHONE_PREFIXES.")
    # The pending log is already counted, hence "more than".
    if await calls_in_last_day(parent["user_id"]) > settings.MAX_DAILY_CALLS_PER_USER:
        raise CallNotAllowed("The daily call limit is used up.")
    await place_parent_call(parent, log_id, is_ad_hoc=is_ad_hoc, attempt_count=attempt_count,
                            retry_origin=retry_origin)
    await schedule_timeout_monitor(log_id)


async def adjust_ad_hoc_calls(parent_id: str, delta: int) -> bool:
    """Compare-and-swap on the allowance. False if there is nothing left to take."""
    for _ in range(3):
        parent = await database.get_parent_context(parent_id)
        remaining = parent.get("ad_hoc_calls_remaining") or 0
        if remaining + delta < 0:
            return False
        response = await database.execute(
            database.table("parents")
            .update({"ad_hoc_calls_remaining": min(remaining + delta, AD_HOC_MONTHLY_LIMIT)})
            .eq("id", parent_id)
            .eq("ad_hoc_calls_remaining", remaining)
        )
        if response.data:
            return True
    return False


async def reset_monthly_allowance(*, force: bool = False) -> int:
    """Refill manual calls once a month. The month is stored, so a restart cannot skip it."""
    month = utc_now().strftime("%Y-%m")
    query = (
        database.table("parents")
        .update({"ad_hoc_calls_remaining": AD_HOC_MONTHLY_LIMIT, "ad_hoc_reset_month": month})
        .eq("is_active", True)
    )
    if not force:
        query = query.neq("ad_hoc_reset_month", month)
    return len((await database.execute(query)).data or [])


async def advance_next_call(parent: dict[str, Any]) -> None:
    """Move the schedule past today so the sweep does not pick the parent up again."""
    next_call = calculate_next_call(
        parent.get("call_frequency", "daily"),
        parent.get("daily_call_time"),
        parent.get("timezone"),
        force_advance=True,
    )
    if next_call:
        await database.execute(
            database.table("parents")
            .update({"next_call_at": next_call.isoformat()})
            .eq("id", parent["id"])
        )


def _is_cancelled(log: dict[str, Any] | None) -> bool:
    extracted = (log or {}).get("extracted_data") or {}
    return bool(extracted.get(RETRY_CHAIN_CANCELLED_KEY))


async def _latest_retry_chain_log(parent_id: str) -> dict[str, Any] | None:
    response = await database.execute(
        database.table("call_logs")
        .select("id, status, attempt_count, created_at, extracted_data")
        .eq("parent_id", parent_id)
        .eq("is_ad_hoc", False)
        .in_("status", [*ACTIVE_STATUSES, "failed"])
        .order("created_at", desc=True)
        .limit(1)
    )
    if not response.data:
        return None
    latest = response.data[0]
    created = parse_iso(latest.get("created_at"))
    if latest.get("attempt_count", 1) >= MAX_ATTEMPTS:
        return None
    if not created or utc_now() - created > RETRY_CHAIN_MAX_AGE:
        return None
    return latest


async def is_retry_chain_cancelled(parent_id: str, attempt_number: int) -> bool:
    latest = await _latest_retry_chain_log(parent_id)
    return bool(
        latest and latest.get("attempt_count") == attempt_number - 1 and _is_cancelled(latest)
    )


async def mark_active_retry_chain_cancelled(parent_id: str) -> None:
    latest = await _latest_retry_chain_log(parent_id)
    if not latest:
        return
    extracted = {
        **(latest.get("extracted_data") or {}),
        RETRY_CHAIN_CANCELLED_KEY: True,
        "retry_chain_cancelled_reason": "manual_reschedule",
        "retry_chain_cancelled_at": utc_now().isoformat(),
    }
    await database.update_call_log(
        latest["id"],
        {
            "extracted_data": extracted,
            "summary": "Retry chain cancelled because the parent schedule was changed.",
        },
    )


async def _broke_down_earlier(log: dict[str, Any]) -> bool:
    """True if this attempt rang after one in the same chain was answered and broke down.

    Such a parent is rung once more and no further. A call that never reached the phone is
    not a ring, so it does not use that one up.
    """
    if log.get("failure_reason") == SYSTEM_ERROR or (log.get("attempt_count") or 1) == 1:
        return False
    response = await database.with_retries(
        lambda: database.execute(
            database.table("call_logs")
            .select("id, attempt_count, failure_reason")
            .eq("parent_id", log["parent_id"])
            .eq("is_ad_hoc", False)
            .order("created_at", desc=True)
            .limit(MAX_ATTEMPTS * 3)
        )
    )
    rows = response.data or []
    ids = [row["id"] for row in rows]
    for row in rows[ids.index(log["id"]) + 1 :] if log["id"] in ids else []:
        if row["failure_reason"] == CALL_DROPPED:
            return True
        if row["attempt_count"] == 1:  # where this chain began
            break
    return False


async def process_call_result(
    parent_id: str,
    status: str,
    call_id: str,
    attempt_count: int = 1,
    is_ad_hoc: bool = False,
) -> None:
    """Follow up a finished call: refund a manual one, or retry a scheduled one.

    Callers must have won the move to a final status first (see `fail_call_once`),
    otherwise the refund or retry happens twice.
    """
    if status in ("completed", "answered"):
        return
    logger.info(f"[CallManager] Call {call_id} failed ({status}), attempt {attempt_count}.")
    try:
        if is_ad_hoc:
            await adjust_ad_hoc_calls(parent_id, 1)
            return
        log = await database.with_retries(lambda: database.get_call_log(call_id))
        if _is_cancelled(log):
            logger.info(f"[CallManager] Retry chain for call {call_id} was cancelled.")
            return
        gave_up = await _broke_down_earlier(log or {})
        if attempt_count < MAX_ATTEMPTS and not gave_up:
            await schedule_call_retry(parent_id, attempt_count + 1, call_id)
            return
        parent = await database.get_parent_context(parent_id)
        await advance_next_call(parent)
        summary = (
            "Not trying again today: an earlier call broke down on our side."
            if gave_up
            else f"Could not reach {parent['name']} after {MAX_ATTEMPTS} attempts."
        )
        await database.execute(
            database.table("call_logs").update({"summary": summary}).eq("id", call_id).eq("status", "failed")
        )
    except Exception as e:
        logger.error(f"[CallManager] Follow-up for call {call_id} failed ({type(e).__name__}).")


async def fail_call_once(
    call_id: str,
    updates: dict[str, Any],
    from_statuses: tuple[str, ...] = ACTIVE_STATUSES,
    *,
    reason: str,
    follow_up: bool = True,
) -> bool:
    """Mark a call failed only if it is still in one of `from_statuses`.

    Only the caller whose update lands runs the retry or refund. Its mark is stored with the
    change, so that it still knows the call is its own if the database's answer is lost.
    """
    mark = uuid.uuid4().hex

    async def close() -> dict[str, Any] | None:
        response = await database.execute(
            database.table("call_logs")
            .update({**updates, "status": "failed", "failure_reason": reason})
            .stamp("extracted_data", CLOSED_BY_KEY, mark)
            .eq("id", call_id)
            .in_("status", list(from_statuses))
        )
        if response.data:
            return response.data[0]
        log = await database.get_call_log(call_id)
        stored = (log or {}).get("extracted_data") or {}
        return log if stored.get(CLOSED_BY_KEY) == mark else None

    row = await database.with_retries(close)
    if not row:
        return False
    if follow_up:
        await process_call_result(
            row["parent_id"],
            "failed",
            call_id,
            attempt_count=row.get("attempt_count") or 1,
            is_ad_hoc=bool(row.get("is_ad_hoc")),
        )
    return True
