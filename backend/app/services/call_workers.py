"""The work behind the call endpoints, shared by HTTP routes and the local scheduler."""

import asyncio
import uuid
from datetime import timedelta
from typing import Any

from fastapi import HTTPException

from app import database
from app.logger import logger
from app.schemas import BusyCallbackRequest, RetryCallRequest, TimeoutMonitorRequest
from app.services.call_manager import (
    ACTIVE_STATUSES,
    CALL_DROPPED,
    NOT_ANSWERED,
    RETRY_CHAIN_MAX_AGE,
    SYSTEM_ERROR,
    adjust_ad_hoc_calls,
    calls_in_last_day,
    dial,
    fail_call_once,
    is_retry_chain_cancelled,
    number_allowed,
    process_call_result,
    set_follow_up,
)
from app.services.communications_guard import (
    CommunicationsStoppedError,
    ensure_communications_allowed,
)
from app.services.parent_service import owned_parent
from app.services.piopiy_calls import RetrySuperseded
from app.services.post_call import had_conversation
from app.utils.scheduling import (
    local_day_start,
    parse_iso,
    to_local,
    utc_now,
    within_calling_hours,
)
from config import settings

PENDING_STUCK_AFTER = timedelta(minutes=3)
LIVE_STUCK_AFTER = timedelta(minutes=30)
UNANSWERED = {
    "summary": "Call was not answered.",
    "transcript": "Call was not picked up within the ring timeout.",
}


def agent_connected() -> bool:
    from app.voice.agent import is_agent_connected

    return is_agent_connected()


def _acknowledged(reason: str, status: str = "error") -> dict[str, str]:
    """A 200 response: the task must not be delivered again."""
    logger.info(f"[Calls] Task dropped: {reason}")
    return {"status": status, "reason": reason}


def is_nonrecoverable(error: Exception) -> bool:
    """Errors that retrying cannot fix: a missing parent, a rejected request, a stop."""
    from piopiy.voice.exceptions import PiopiyValidationError

    if isinstance(error, (ValueError, CommunicationsStoppedError, PiopiyValidationError)):
        return True
    status = getattr(error, "status_code", None)
    if isinstance(status, int) and 400 <= status < 500 and status not in (408, 429):
        return True
    text = str(error)
    code = getattr(error, "code", None)
    return (
        code in ("22P02", "23503")
        or "23503" in text
        or "foreign key" in text.lower()
    )


async def find_active_call_logs(parent_id: str) -> list[dict[str, Any]]:
    response = await database.execute(
        database.table("call_logs")
        .select("id")
        .eq("parent_id", parent_id)
        .in_("status", list(ACTIVE_STATUSES))
        .gte("created_at", (utc_now() - timedelta(hours=1)).isoformat())
        .limit(1)
    )
    return response.data or []


def _blocked_reason(parent: dict[str, Any]) -> str | None:
    if not parent.get("is_active") or parent.get("deleted_at"):
        return "Parent is inactive."
    paused_until = parse_iso(parent.get("paused_until"))
    if paused_until and paused_until > utc_now():
        return "Parent is paused."
    return None


async def _prepare_automated(parent_id: str) -> tuple[dict | None, dict | None]:
    """Gates shared by retries and callbacks: (parent, None) or (None, response)."""
    try:
        await ensure_communications_allowed()
    except CommunicationsStoppedError:
        return None, _acknowledged("Communications are stopped.", "cancelled")
    if not agent_connected():
        raise HTTPException(status_code=503, detail="Voice agent is disconnected.")
    try:
        parent = await database.get_parent_context(parent_id)
    except Exception as e:
        if is_nonrecoverable(e):
            return None, _acknowledged("Parent not found.")
        logger.error(f"[Calls] Could not load parent ({type(e).__name__}).")
        raise HTTPException(status_code=500, detail="Could not load parent.") from e
    reason = _blocked_reason(parent)
    if reason:
        return None, _acknowledged(reason)
    return parent, None


async def _insert_automated_log(
    log_id: str, parent_id: str, attempt_count: int, is_ad_hoc: bool
) -> dict | None:
    try:
        await database.insert_pending_call_log(log_id, parent_id, attempt_count, is_ad_hoc)
    except Exception as e:
        if getattr(e, "code", None) == "23505":
            return _acknowledged("This task has already been handled.")
        if is_nonrecoverable(e):
            return _acknowledged("Parent is not in this database.")
        logger.error(f"[Calls] Could not insert call log ({type(e).__name__}).")
        raise HTTPException(status_code=500, detail="Could not record the call.") from e
    return None


def _dial_failed(error: Exception) -> dict:
    if is_nonrecoverable(error):
        return _acknowledged("The call could not be placed.")
    raise HTTPException(status_code=500, detail="Could not place the call.") from error


async def _retry_is_moot(parent: dict[str, Any]) -> str | None:
    """Why a retry should not dial now: a live call, or one already completed today."""
    try:
        if await find_active_call_logs(parent["id"]):
            return "A call is already active."
        since = local_day_start(parent.get("timezone")).isoformat()
        calls = await database.get_calls_since(parent["id"], since)
    except Exception as e:
        logger.error(f"[Calls] Retry checks failed ({type(e).__name__}).")
        raise HTTPException(status_code=500, detail="Retry execution failed.") from e
    if any(c.get("status") == "completed" for c in calls):
        return "A call has already completed today."
    return None


async def _superseded(payload: RetryCallRequest) -> bool:
    if not payload.failed_call_id:
        return False
    origin = await database.get_call_log(payload.failed_call_id)
    return bool(origin and (origin["parent_id"] != payload.parent_id or origin["status"] != "failed"))


async def execute_retry(payload: RetryCallRequest) -> dict:
    if await _superseded(payload):
        return _acknowledged("The originating failure no longer applies.", "cancelled")
    response = await _run_retry(payload)  # raising means: deliver this task again
    if payload.failed_call_id:
        await set_follow_up(payload.failed_call_id, None)
    return response


async def _run_retry(payload: RetryCallRequest) -> dict:
    parent, response = await _prepare_automated(payload.parent_id)
    if response:
        return response
    if await is_retry_chain_cancelled(payload.parent_id, payload.attempt_number):
        return _acknowledged("The retry chain was cancelled.", "cancelled")
    if not within_calling_hours(parent.get("timezone")):
        return _acknowledged("Outside calling hours.", "cancelled")

    reason = await _retry_is_moot(parent)
    if reason:
        return _acknowledged(reason, "cancelled")

    # One log id per failed call, so a redelivered task cannot insert, and so cannot dial, twice.
    log_id = str(
        uuid.uuid5(uuid.NAMESPACE_URL, f"retry:{payload.failed_call_id}")
        if payload.failed_call_id
        else uuid.uuid4()
    )
    response = await _insert_automated_log(log_id, payload.parent_id, payload.attempt_number, False)
    if response:
        return response
    try:
        if await _superseded(payload):
            raise RetrySuperseded
        await dial(parent, log_id, is_ad_hoc=False, attempt_count=payload.attempt_number,
                   retry_origin=payload.failed_call_id)
    except RetrySuperseded:
        await fail_call_once(
            log_id, {"summary": "Retry cancelled before dialing."}, ("pending",),
            reason=CALL_DROPPED, follow_up=False,
        )
        return _acknowledged("The originating failure no longer applies.", "cancelled")
    except Exception as e:
        logger.error(f"[Calls] Retry dial failed ({type(e).__name__}).")
        # A transient failure uses up an attempt and the chain carries on with a new task.
        await fail_call_once(
            log_id,
            {"summary": "Failed to trigger retry."},
            reason=SYSTEM_ERROR,
            follow_up=not is_nonrecoverable(e),
        )
        return _acknowledged("The call could not be placed.")
    return {"status": "success", "log_id": log_id}


async def _call_completed_since(parent_id: str, originating_call_id: str) -> bool:
    origin = await database.get_call_log(originating_call_id)
    if not origin:
        return False
    response = await database.execute(
        database.table("call_logs")
        .select("id")
        .eq("parent_id", parent_id)
        .gt("created_at", origin["created_at"])
        .eq("status", "completed")
        .limit(1)
    )
    return bool(response.data)


async def _awaiting_reschedule(parent: dict[str, Any]) -> bool:
    """True if today's latest call asked for this callback."""
    since = local_day_start(parent.get("timezone")).isoformat()
    calls = await database.get_calls_since(parent["id"], since)
    if not calls:
        return False
    latest = max(calls, key=lambda c: parse_iso(c["created_at"]))
    extracted = latest.get("extracted_data") or {}
    return latest.get("status") == "failed" and bool(extracted.get("dynamic_reschedule"))


async def execute_busy_callback(payload: BusyCallbackRequest) -> dict:
    response = await _run_busy_callback(payload)  # raising means: deliver this task again
    if payload.originating_call_id:
        await set_follow_up(payload.originating_call_id, None)
    return response


async def _run_busy_callback(payload: BusyCallbackRequest) -> dict:
    parent, response = await _prepare_automated(payload.parent_id)
    if response:
        return response
    # A call back resumed after an outage must not ring in the night.
    if not within_calling_hours(parent.get("timezone")):
        return _acknowledged("Outside calling hours.", "cancelled")
    try:
        if await find_active_call_logs(payload.parent_id):
            return _acknowledged("A call is already active.")
        if payload.originating_call_id and await _call_completed_since(
            payload.parent_id, payload.originating_call_id
        ):
            return _acknowledged("A call has completed since the callback was requested.")
        next_call = parse_iso(parent.get("next_call_at"))
        if not payload.is_ad_hoc and next_call and next_call > utc_now():
            if not await _awaiting_reschedule(parent):
                return _acknowledged("Today's call is already done or rescheduled.")
    except Exception as e:
        logger.error(f"[Calls] Callback checks failed ({type(e).__name__}).")
        raise HTTPException(status_code=500, detail="Busy callback execution failed.") from e

    log_id = str(uuid.uuid4())
    response = await _insert_automated_log(log_id, payload.parent_id, 1, payload.is_ad_hoc)
    if response:
        return response
    try:
        await dial(parent, log_id, is_ad_hoc=payload.is_ad_hoc, attempt_count=1)
    except Exception as e:
        logger.error(f"[Calls] Callback dial failed ({type(e).__name__}).")
        # A manual call gets its credit back now and is not retried, so it is refunded once.
        await fail_call_once(
            log_id,
            {"summary": "Failed to trigger busy callback."},
            reason=SYSTEM_ERROR,
            follow_up=payload.is_ad_hoc,
        )
        if payload.is_ad_hoc:
            return _acknowledged("The call could not be placed.")
        # There is a record of the attempt now, so a restart must not place it again.
        if payload.originating_call_id:
            await set_follow_up(payload.originating_call_id, None)
        return _dial_failed(e)
    return {"status": "success", "log_id": log_id}


async def monitor_timeout(payload: TimeoutMonitorRequest) -> dict:
    """Fail a call that is still ringing. A live conversation is left alone."""
    try:
        log = await database.get_call_log(payload.call_log_id)
        if not log:
            return {"status": "not_found"}
        # With the agent offline the parent may well have answered, to nobody.
        reason = NOT_ANSWERED if agent_connected() else SYSTEM_ERROR
        if log["status"] != "pending" or not await fail_call_once(
            payload.call_log_id, UNANSWERED, ("pending",), reason=reason
        ):
            return {"status": "ok", "reason": "call_was_answered"}
        return {"status": "ok", "reason": "marked_failed_and_processed"}
    except Exception as e:
        logger.error(f"[Calls] Timeout check failed ({type(e).__name__}).")
        if is_nonrecoverable(e):
            return _acknowledged("The timeout check cannot be run.")
        # A 5xx makes the scheduler deliver the task again.
        raise HTTPException(status_code=500, detail="Timeout check failed.") from e


async def _close_stuck(log: dict[str, Any], age: timedelta) -> bool:
    status = log["status"]
    extracted = log.get("extracted_data") or {}
    if (
        status == "processing"  # the session finished; only saving its result did not
        and not extracted.get("dynamic_reschedule")
        and had_conversation(log.get("transcript") or "", extracted)
    ):
        response = await database.execute(
            database.table("call_logs")
            .update({"status": "completed", "summary": "The call summary could not be saved."})
            .eq("id", log["id"])
            .eq("status", "processing")
        )
        return bool(response.data)
    updates = UNANSWERED if status == "pending" else {"summary": "The call did not finish."}
    # An old scheduled call is closed without starting a late retry chain.
    follow_up = bool(log.get("is_ad_hoc")) or age <= RETRY_CHAIN_MAX_AGE
    reason = NOT_ANSWERED if status == "pending" else CALL_DROPPED
    return await fail_call_once(
        log["id"], updates, (status,), reason=reason, follow_up=follow_up
    )


async def recover_stuck_calls() -> int:
    """Close calls whose timer or session was lost. Returns how many were closed."""
    now = utc_now()
    response = await database.execute(
        database.table("call_logs")
        .select("id, status, created_at, is_ad_hoc, transcript, extracted_data")
        .in_("status", list(ACTIVE_STATUSES))
        .gte("created_at", (now - timedelta(hours=24)).isoformat())
    )
    closed = 0
    for log in response.data or []:
        age = now - parse_iso(log["created_at"])
        if age < (PENDING_STUCK_AFTER if log["status"] == "pending" else LIVE_STUCK_AFTER):
            continue
        try:
            closed += await _close_stuck(log, age)
        except Exception as e:  # one bad row must not stop the others
            logger.error(f"[Calls] Could not recover call {log['id']} ({type(e).__name__}).")
    return closed


async def _wait_for_agent() -> None:
    for _ in range(10):
        if agent_connected():
            return
        await asyncio.sleep(0.5)
    raise HTTPException(
        status_code=503, detail="Voice agent is offline. Please try again in a few seconds."
    )


async def trigger_call(parent_id: str, user_id: str) -> dict[str, str]:
    """A manual call requested by the family."""
    try:
        await ensure_communications_allowed()
    except CommunicationsStoppedError as e:
        raise HTTPException(status_code=503, detail="Outbound calls are currently stopped.") from e
    await _wait_for_agent()
    parent = await owned_parent(parent_id, user_id)
    if not number_allowed(parent["phone_number"]):
        raise HTTPException(status_code=400, detail="Calls to this country are not allowed.")
    # Before anything is spent: whoever presses the button may be in another time zone.
    now = utc_now()
    if not within_calling_hours(parent.get("timezone"), now):
        local = to_local(now, parent.get("timezone")).strftime("%I:%M %p").lstrip("0")
        raise HTTPException(
            status_code=400,
            detail=(
                f"It is {local} for {parent['name']} right now. "
                "Calls are only placed between 7 AM and midnight their time."
            ),
        )
    if await calls_in_last_day(user_id) >= settings.MAX_DAILY_CALLS_PER_USER:
        raise HTTPException(
            status_code=429, detail="You have reached the daily call limit. Try again tomorrow."
        )

    try:
        active = await find_active_call_logs(parent_id)
    except Exception as e:
        logger.error(f"[Calls] Active-call check failed ({type(e).__name__}).")
        active = []
    if active:
        raise HTTPException(status_code=409, detail="A call is already in progress for this parent.")

    if not await adjust_ad_hoc_calls(parent_id, -1):
        raise HTTPException(status_code=403, detail="No ad-hoc calls remaining for this month.")

    log_id = str(uuid.uuid4())
    try:
        await database.insert_pending_call_log(log_id, parent_id, is_ad_hoc=True)
    except Exception as e:
        logger.error(f"[Calls] Could not insert call log ({type(e).__name__}).")
        await adjust_ad_hoc_calls(parent_id, 1)
        raise HTTPException(status_code=500, detail="Failed to trigger call.") from e
    try:
        await dial(parent, log_id, is_ad_hoc=True, attempt_count=1)
    except Exception as e:
        logger.error(f"[Calls] Manual dial failed ({type(e).__name__}).")
        # Never dialled: give the credit back, unless another path already closed this call.
        failed = await fail_call_once(
            log_id,
            {"transcript": "The call could not be placed."},
            reason=SYSTEM_ERROR,
            follow_up=False,
        )
        if failed:
            await process_call_result(parent_id, "failed", log_id, is_ad_hoc=True)
        raise HTTPException(status_code=500, detail="Failed to trigger call.") from e
    return {"message": "Call triggered", "call_id": log_id, "log_id": log_id}
