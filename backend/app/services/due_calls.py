"""The once-a-minute sweep that places scheduled calls."""

import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Any

from app import database
from app.logger import logger
from app.services.call_manager import SYSTEM_ERROR, dial, fail_call_once
from app.services.call_workers import agent_connected, find_active_call_logs, is_nonrecoverable
from app.services.communications_guard import (
    CommunicationsStoppedError,
    ensure_communications_allowed,
)
from app.utils.scheduling import (
    calculate_next_call,
    local_day_start,
    parse_iso,
    to_local,
    utc_now,
    within_calling_hours,
)

_sweep_lock = asyncio.Lock()


async def _is_due(parent: dict[str, Any], now: datetime) -> bool:
    paused_until = parse_iso(parent.get("paused_until"))
    if paused_until and paused_until > now:
        return False

    tz_name = parent.get("timezone")
    next_call = parse_iso(parent.get("next_call_at"))
    if next_call is None:
        daily_time = (parent.get("daily_call_time") or "")[:5]
        return within_calling_hours(tz_name, now) and daily_time == to_local(
            now, tz_name
        ).strftime("%H:%M")

    if next_call > now:
        return False
    same_day = to_local(next_call, tz_name).date() == to_local(now, tz_name).date()
    if same_day and within_calling_hours(tz_name, now):
        return True

    # Stale (a missed day, an expired pause) or too late at night: move on without calling.
    upcoming = calculate_next_call(
        parent.get("call_frequency", "daily"),
        parent.get("daily_call_time"),
        tz_name,
        now_utc=now,
    )
    if upcoming:
        await database.execute(
            database.table("parents")
            .update({"next_call_at": upcoming.isoformat()})
            .eq("id", parent["id"])
        )
    return False


def _already_called(parent: dict[str, Any], last_call: dict | None, now: datetime) -> bool:
    """One scheduled call a day. A later reschedule overrides only an unanswered one."""
    if not last_call:
        return False
    called_at = parse_iso(last_call["created_at"])
    if called_at < local_day_start(parent.get("timezone"), now):
        return False
    if last_call.get("status") in ("completed", "in-progress", "processing"):
        return True
    next_call = parse_iso(parent.get("next_call_at"))
    return not (next_call and next_call > called_at)


async def _place_scheduled_call(parent: dict[str, Any]) -> bool:
    log_id = str(uuid.uuid4())
    try:
        if await find_active_call_logs(parent["id"]):
            return False
        await database.insert_pending_call_log(log_id, parent["id"])
        await dial(parent, log_id, is_ad_hoc=False, attempt_count=1)
    except Exception as e:
        logger.error(f"[DueCalls] Call for parent {parent['id']} failed ({type(e).__name__}).")
        # A transient failure enters the normal retry chain.
        await fail_call_once(
            log_id,
            {"transcript": "The call could not be placed."},
            reason=SYSTEM_ERROR,
            follow_up=not is_nonrecoverable(e),
        )
        return False
    return True


def _log_skipped(parent: dict[str, Any], error: Exception) -> None:
    """One parent's failure must not stop the sweep for the others."""
    logger.error(f"[DueCalls] Skipped parent {parent.get('id')} ({type(error).__name__}).")


async def _sweep(now: datetime) -> int:
    response = await database.execute(
        database.table("parents").select("*").eq("is_active", True).is_("deleted_at", "null")
    )
    due = []
    for parent in response.data or []:
        try:
            if await _is_due(parent, now):
                due.append(parent)
        except Exception as e:
            _log_skipped(parent, e)
    if not due:
        return 0

    # 26 hours covers the longest local day.
    logs = await database.execute(
        database.table("call_logs")
        .select("parent_id, created_at, status")
        .in_("parent_id", [p["id"] for p in due])
        .eq("is_ad_hoc", False)
        .gte("created_at", (now - timedelta(hours=26)).isoformat())
        .order("created_at")
    )
    last_calls = {log["parent_id"]: log for log in logs.data or []}

    triggered = 0
    for parent in due:
        try:
            if not _already_called(parent, last_calls.get(parent["id"]), now):
                triggered += await _place_scheduled_call(parent)
        except Exception as e:
            _log_skipped(parent, e)
    return triggered


async def run_due_calls(now_utc: datetime | None = None) -> dict[str, Any]:
    def result(triggered: int, message: str | None = None, status: str = "success") -> dict:
        return {"status": status, "triggered": triggered, **({"message": message} if message else {})}

    if _sweep_lock.locked():
        return result(0, "A sweep is already running.")
    async with _sweep_lock:
        try:
            await ensure_communications_allowed()
        except CommunicationsStoppedError:
            return result(0, "Communications stopped; scheduled calls dropped.")
        if not agent_connected():
            logger.warning("[DueCalls] Voice agent is offline; skipping this minute.")
            return result(0, "Voice agent is offline.", "error")
        triggered = await _sweep(now_utc or utc_now())
        if triggered:
            logger.info(f"[DueCalls] Placed {triggered} scheduled call(s).")
        return result(triggered)
