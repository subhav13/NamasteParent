"""Piopiy call status webhooks. Raw payloads and recording URLs are never logged."""

import asyncio
import json
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, field_validator

from app import database
from app.logger import logger
from app.services.call_manager import (
    CALL_DROPPED,
    NOT_ANSWERED,
    SYSTEM_ERROR,
    fail_call_once,
)
from app.services.call_workers import is_nonrecoverable
from app.services.recording_service import delete_recording
from config import settings

FAILURE_STATUSES = {
    "failed",
    "busy",
    "no-answer",
    "not-answered",
    "rejected",
    "canceled",
    "timeout",
}
UNANSWERED_STATUSES = {"busy", "no-answer", "not-answered", "rejected"}
NON_TERMINAL_STATUSES = {"queued", "ringing", "in-progress", "answered"}


class _CallRef(BaseModel):
    log_id: str | None = None
    parent_id: str | None = None

    @field_validator("log_id", "parent_id", mode="before")
    @classmethod
    def _blank_is_none(cls, value: Any) -> str | None:
        return str(value or "").strip() or None


class PiopiyCallbackPayload(_CallRef):
    status: str
    variables: _CallRef | None = None

    @field_validator("status", mode="before")
    @classmethod
    def _normalize_status(cls, value: Any) -> str:
        normalized = str(value or "").strip().lower()
        if not normalized:
            raise ValueError("status is required")
        return normalized


def _recording_url(data: dict[str, Any]) -> str | None:
    variables = data.get("variables") or {}
    recording = data.get("recording")
    nested = recording if isinstance(recording, dict) else {}
    url = (
        data.get("record_url")
        or data.get("recording_url")
        or nested.get("file_url")
        or nested.get("url")
        or (recording if isinstance(recording, str) else None)
        or data.get("record")
        or variables.get("record_url")
    )
    if isinstance(url, str) and url:
        return url
    filename = (
        data.get("filename")
        or data.get("fileName")
        or data.get("file_name")
        or nested.get("file_name")
        or variables.get("filename")
    )
    org_id = (
        data.get("org_id")
        or data.get("orgId")
        or variables.get("org_id")
        or settings.PIOPIY_ORG_ID
    )
    if org_id and filename:
        return f"https://api.piopiy.com/play/{org_id}/{filename}"
    return None


async def _on_completed(log: dict, parent: dict, data: dict) -> None:
    """The phone leg ended. Post-call processing owns the result of an answered call."""
    url = _recording_url(data)
    if url:
        if parent.get("allow_audio_recording") is True:
            await database.update_call_log(log["id"], {"recording_url": url})
        else:
            deleted = await asyncio.to_thread(delete_recording, url)
            logger.info(f"[Webhook] Discarded an unconsented recording (deleted={deleted}).")
    if log["status"] == "pending":
        # Nobody ever joined the conversation.
        await fail_call_once(
            log["id"],
            {"summary": "Call ended without a conversation."},
            ("pending",),
            reason=NOT_ANSWERED,
        )


async def handle_status_callback(body: bytes) -> dict[str, str]:
    try:
        payload = PiopiyCallbackPayload.model_validate_json(body)
        data = json.loads(body)
    except ValueError as e:
        raise HTTPException(status_code=422, detail="Invalid webhook payload.") from e

    variables = payload.variables or _CallRef()
    log_id = payload.log_id or variables.log_id
    parent_id = payload.parent_id or variables.parent_id
    if not log_id or not parent_id:
        return {"status": "ignored", "reason": "missing_identifiers"}

    try:
        try:
            parent = await database.get_parent_context(parent_id)
        except Exception as e:
            if not is_nonrecoverable(e):
                raise
            # Usually a webhook meant for another environment sharing the same account.
            return {"status": "ignored", "reason": "parent_not_found_in_this_environment"}

        log = await database.get_call_log(log_id)
        if not log:
            return {"status": "ignored", "reason": "log_not_found"}
        if log["parent_id"] != parent_id:
            raise HTTPException(status_code=403, detail="log_id does not belong to parent_id")

        status = payload.status
        if status == "completed":
            await _on_completed(log, parent, data)
            return {"status": "ok"}
        if status in NON_TERMINAL_STATUSES:
            return {"status": "ignored", "reason": "non_terminal_status"}
        if status not in FAILURE_STATUSES:
            logger.warning(f"[Webhook] Unknown status for call {log_id}.")
            return {"status": "ignored", "reason": "unknown_status"}

        reason = "Call was not picked up" if status in UNANSWERED_STATUSES else "Call failed"
        message = f"{reason}. Status: {status}"
        ours = CALL_DROPPED if log["status"] == "in-progress" else SYSTEM_ERROR
        if not await fail_call_once(
            log_id,
            {"transcript": message, "summary": message},
            ("pending", "in-progress"),
            reason=NOT_ANSWERED if status in UNANSWERED_STATUSES else ours,
        ):
            return {"status": "ignored", "reason": "already_finalized"}
        return {"status": "ok"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[Webhook] Callback processing failed ({type(e).__name__}).")
        return {"status": "error", "message": "Callback processing failed."}
