"""Parent profiles: ownership, schedule changes and the reshaping of call logs."""

from datetime import datetime, timedelta
from typing import Any

from fastapi import HTTPException

from app import database, languages
from app.logger import logger
from app.schemas import CallLogResponse, ParentCreate, ParentUpdate
from app.services import doses, evidence
from app.services.call_manager import mark_active_retry_chain_cancelled, number_allowed
from app.utils.scheduling import calculate_next_call, local_day_start, parse_iso, utc_now
from config import settings

SCHEDULE_FIELDS = ("daily_call_time", "call_frequency", "timezone")


def recording_path(parent_id: str, log_id: str) -> str:
    return f"/api/parents/{parent_id}/recordings/{log_id}"


def _present(parent: dict) -> dict:
    """The API always names the language a call would use."""
    parent["language"] = languages.call_language(parent.get("language"))
    return parent


async def owned_parent(parent_id: str, user_id: str) -> dict[str, Any]:
    try:
        parent = await database.get_parent_context(parent_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail="Parent not found.") from e
    if parent.get("deleted_at") or not parent.get("is_active"):
        raise HTTPException(status_code=404, detail="Parent not found.")
    if parent.get("user_id") != user_id:
        raise HTTPException(status_code=403, detail="You do not have access to this parent.")
    return parent


async def list_parents(user_id: str) -> list[dict[str, Any]]:
    parents = await database.get_family(user_id)
    latest = [log["id"] for parent in parents for log in parent["call_logs"]]
    translations = await database.get_translations(user_id, latest)
    for parent in parents:
        for log in parent["call_logs"]:
            log["translation"] = translations.get(log["id"])
            if log.get("recording_url"):
                log["recording_url"] = recording_path(parent["id"], log["id"])
    return [_present(parent) for parent in parents]


def _write_error(error: database.DatabaseError) -> HTTPException:
    if error.code == "23505":
        return HTTPException(status_code=409, detail="This phone number is already registered.")
    if error.code == "23514" and "maximum of" in (error.message or ""):
        return HTTPException(status_code=400, detail="You can add up to 4 parents.")
    logger.error(f"[Parents] Write failed with database code {error.code}.")
    return HTTPException(status_code=500, detail="Could not save the parent.")


def _check_destination(phone_number: str) -> None:
    if not number_allowed(phone_number):
        prefixes = " or ".join(settings.allowed_phone_prefixes)
        raise HTTPException(
            status_code=400, detail=f"Calls can only be placed to numbers starting with {prefixes}."
        )


async def _spent_allowance(phone_number: str, user_id: str) -> dict[str, Any]:
    """Removing someone and adding them again must not refill their manual calls."""
    response = await database.execute(
        database.table("parents")
        .select("ad_hoc_calls_remaining, ad_hoc_reset_month")
        .eq("user_id", user_id)
        .eq("phone_number", phone_number)
        .order("created_at", desc=True)
        .limit(1)
    )
    previous = response.data[0] if response.data else {}
    return {k: v for k, v in previous.items() if k.startswith("ad_hoc_") and v is not None}


async def create_parent(payload: ParentCreate, user_id: str) -> dict[str, Any]:
    _check_destination(payload.phone_number)
    row = payload.model_dump(exclude={"consent_confirmed"})
    row |= {
        "user_id": user_id,
        "verification_status": "verified",
        "consent_confirmed_at": utc_now().isoformat(),
    }
    row |= await _spent_allowance(payload.phone_number, user_id)
    next_call = calculate_next_call(
        payload.call_frequency, payload.daily_call_time, payload.timezone
    )
    if next_call:
        row["next_call_at"] = next_call.isoformat()
    try:
        response = await database.execute(database.table("parents").insert(row))
    except database.DatabaseError as e:
        raise _write_error(e) from e
    return _present({**response.data[0], "medicines_confirmed": False})


async def _reschedule(parent: dict, changes: dict) -> dict[str, Any]:
    """The extra columns to write for a schedule change, or 429 if over the weekly quota."""
    now = utc_now()
    window_start = parse_iso(parent.get("reschedule_window_start"))
    expired = not window_start or now - window_start > timedelta(days=7)
    count = 0 if expired else parent.get("reschedule_count_this_week") or 0
    if count >= settings.MAX_WEEKLY_RESCHEDULES:
        days_left = max(1, 7 - (now - window_start).days)
        raise HTTPException(
            status_code=429,
            detail=(
                f"You have reached the limit of {settings.MAX_WEEKLY_RESCHEDULES} schedule "
                f"changes per week. Try again in {days_left} day(s)."
            ),
        )
    extra: dict[str, Any] = {"reschedule_count_this_week": count + 1}
    if expired:
        extra["reschedule_window_start"] = now.isoformat()

    schedule = {**parent, **changes}
    # A new time must not buy a second call on a day that already had one.
    calls = await database.get_calls_since(
        parent["id"], local_day_start(schedule.get("timezone"), now).isoformat()
    )
    called_today = any(
        not c.get("is_ad_hoc") and c.get("status") in ("completed", "in-progress", "processing")
        for c in calls
    )
    next_call = calculate_next_call(
        schedule.get("call_frequency", "daily"),
        schedule.get("daily_call_time"),
        schedule.get("timezone"),
        force_advance=called_today,
    )
    if next_call:
        extra["next_call_at"] = next_call.isoformat()
    return extra


async def update_parent(parent_id: str, payload: ParentUpdate, user_id: str) -> dict[str, Any]:
    parent = await owned_parent(parent_id, user_id)
    changes = payload.model_dump(exclude_none=True)
    consent = changes.pop("consent_confirmed", None)

    if changes.get("phone_number") not in (None, parent["phone_number"]):
        _check_destination(changes["phone_number"])
        if consent is not True:
            raise HTTPException(
                status_code=400,
                detail="Please confirm that the person at the new number agreed to be called.",
            )
        changes |= {
            "verification_status": "verified",
            "consent_confirmed_at": utc_now().isoformat(),
            "allow_audio_recording": None,
        }

    current = {**parent, "daily_call_time": (parent.get("daily_call_time") or "")[:5]}
    schedule_changed = any(f in changes and changes[f] != current.get(f) for f in SCHEDULE_FIELDS)
    if schedule_changed:
        changes |= await _reschedule(parent, changes)
    if not changes:
        parent.pop("users", None)
        return _present(parent)

    try:
        response = await database.execute(
            database.table("parents").update(changes).eq("id", parent_id)
        )
    except database.DatabaseError as e:
        raise _write_error(e) from e
    if not response.data:
        raise HTTPException(status_code=500, detail="Could not save the parent.")
    if schedule_changed:
        try:
            await mark_active_retry_chain_cancelled(parent_id)
        except Exception as e:
            logger.warning(f"[Parents] Could not cancel the retry chain ({type(e).__name__}).")
    saved = {**response.data[0], "medicines_confirmed": parent["medicines_confirmed"]}
    return _present(saved)


async def set_pause(parent_id: str, user_id: str, paused_until: datetime | None) -> None:
    parent = await owned_parent(parent_id, user_id)
    changes: dict[str, Any] = {"paused_until": paused_until.isoformat() if paused_until else None}
    if paused_until is None:
        next_call = calculate_next_call(
            parent.get("call_frequency", "daily"),
            parent.get("daily_call_time"),
            parent.get("timezone"),
        )
        if next_call:
            changes["next_call_at"] = next_call.isoformat()
    await database.execute(database.table("parents").update(changes).eq("id", parent_id))


def to_log_response(
    parent_id: str, log: dict[str, Any], reminders: list[dict] = (), timezone: str | None = None
) -> CallLogResponse:
    """Flatten extracted data and replace the provider URL with our proxy path.

    `reminders` and `timezone` are the parent's, for the day of each answer about a medicine.
    """
    extracted = {k: v for k, v in (log.get("extracted_data") or {}).items() if v is not None}
    if answers := extracted.get("medicine_answers"):
        extracted["medicine_answers"] = doses.with_days(answers, log["created_at"], reminders, timezone)
    extracted["evidence_pending"] = evidence.still_pending(
        extracted.get("evidence_pending"), log["created_at"]
    )
    fields = CallLogResponse.model_fields
    data = {k: v for k, v in extracted.items() if k in fields}
    data |= {k: v for k, v in log.items() if k in fields and v is not None}
    data["recording_url"] = (
        recording_path(parent_id, log["id"]) if log.get("recording_url") else None
    )
    return CallLogResponse(**data)
