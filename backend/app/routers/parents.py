"""Parent profiles, call history, recordings and trends."""

import asyncio
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from app import database
from app.dependencies import check_subscription, get_current_user_id
from app.logger import logger
from app.schemas import (
    CallLogResponse,
    NoteTranslation,
    NoteTranslationRequest,
    ParentCreate,
    ParentUpdate,
    PauseRequest,
)
from app.services import call_notes, parent_service
from app.services.metrics_service import mini_trend
from app.services.recording_service import delete_recording, is_trusted_recording_url
from config import settings

router = APIRouter(prefix="/parents", tags=["parents"])

UserId = Annotated[str, Depends(get_current_user_id)]
Allowed = [Depends(check_subscription)]


@router.get("")
async def list_parents(user_id: UserId) -> list[dict]:
    return await parent_service.list_parents(user_id)


@router.post("", status_code=201, dependencies=Allowed)
async def create_parent(payload: ParentCreate, user_id: UserId) -> dict:
    return await parent_service.create_parent(payload, user_id)


@router.put("/{parent_id}", dependencies=Allowed)
async def update_parent(parent_id: str, payload: ParentUpdate, user_id: UserId) -> dict:
    return await parent_service.update_parent(parent_id, payload, user_id)


@router.delete("/{parent_id}", status_code=204)
async def delete_parent(parent_id: str, user_id: UserId) -> None:
    await parent_service.owned_parent(parent_id, user_id)
    await database.soft_delete_parents("id", parent_id, user_id)


@router.post("/{parent_id}/pause", dependencies=Allowed)
async def pause(parent_id: str, payload: PauseRequest, user_id: UserId) -> dict:
    await parent_service.set_pause(parent_id, user_id, payload.paused_until)
    return {
        "status": "paused",
        "parent_id": parent_id,
        "paused_until": payload.paused_until.isoformat(),
    }


@router.post("/{parent_id}/unpause", dependencies=Allowed)
async def unpause(parent_id: str, user_id: UserId) -> dict:
    await parent_service.set_pause(parent_id, user_id, None)
    return {"status": "unpaused", "parent_id": parent_id}


@router.get("/{parent_id}/logs")
async def call_logs(parent_id: str, user_id: UserId) -> list[CallLogResponse]:
    parent = await parent_service.owned_parent(parent_id, user_id)
    logs = await database.get_parent_call_logs(parent_id, limit=30)
    try:
        reminders = await database.get_confirmed_reminders(parent_id)
    except Exception as e:  # the history must not be lost for want of them
        logger.warning(f"[Parents] No reminders to date the answers by ({type(e).__name__}).")
        reminders = []
    translations = await database.get_translations(user_id, [log["id"] for log in logs])
    for log in logs:
        log["translation"] = translations.get(log["id"])
    return [
        parent_service.to_log_response(parent_id, log, reminders, parent.get("timezone"))
        for log in logs
    ]


async def _owned_log(parent_id: str, log_id: str, user_id: str) -> dict:
    await parent_service.owned_parent(parent_id, user_id)
    log = await database.get_call_log(log_id)
    if not log or log["parent_id"] != parent_id:
        raise HTTPException(status_code=404, detail="Call log not found.")
    return log


async def _recording_url(parent_id: str, log_id: str, user_id: str) -> str | None:
    return (await _owned_log(parent_id, log_id, user_id)).get("recording_url")


@router.post("/{parent_id}/logs/{log_id}/translation")
async def translate_note(
    parent_id: str, log_id: str, payload: NoteTranslationRequest, user_id: UserId
) -> NoteTranslation:
    log = await _owned_log(parent_id, log_id, user_id)
    if not (log.get("summary") or "").strip():
        raise HTTPException(status_code=404, detail="This call has no summary to translate.")
    return NoteTranslation(**await call_notes.requested(user_id, log, payload.language))


@router.get("/{parent_id}/recordings/{log_id}")
async def stream_recording(parent_id: str, log_id: str, user_id: UserId) -> StreamingResponse:
    url = await _recording_url(parent_id, log_id, user_id)
    if not url:
        raise HTTPException(status_code=404, detail="Recording not available for this call.")
    if not settings.PIOPIY_API_TOKEN:
        raise HTTPException(status_code=500, detail="Recordings are not configured.")
    failure = HTTPException(status_code=502, detail="Could not fetch the recording.")
    if not is_trusted_recording_url(url):
        logger.warning(f"[Recording] Refused an untrusted recording host for call {log_id}.")
        raise failure

    client = httpx.AsyncClient(timeout=30)
    try:
        upstream = await client.send(
            client.build_request(
                "GET", url, headers={"Authorization": f"Bearer {settings.PIOPIY_API_TOKEN}"}
            ),
            stream=True,
        )
    except httpx.HTTPError as e:
        await client.aclose()
        raise failure from e
    if upstream.status_code != 200:
        logger.error(f"[Recording] Provider returned {upstream.status_code} for call {log_id}.")
        await upstream.aclose()
        await client.aclose()
        raise failure

    async def body():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    extension = "wav" if url.endswith(".wav") else "mp3"
    return StreamingResponse(
        body(),
        media_type="audio/wav" if extension == "wav" else "audio/mpeg",
        headers={
            "Content-Disposition": f"inline; filename={log_id}.{extension}",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/{parent_id}/recordings/{log_id}")
async def remove_recording(parent_id: str, log_id: str, user_id: UserId) -> dict:
    url = await _recording_url(parent_id, log_id, user_id)
    if url:
        if not await asyncio.to_thread(delete_recording, url):
            raise HTTPException(
                status_code=502, detail="Could not delete the recording. Please try again."
            )
        await database.update_call_log(log_id, {"recording_url": None})
    return {"status": "success", "message": "Call recording deleted."}


async def _metrics(parent_id: str, user_id: str, columns: str, days: int) -> list[dict]:
    """The most recent `days` rows, oldest first."""
    await parent_service.owned_parent(parent_id, user_id)
    response = await database.execute(
        database.table("parent_daily_metrics")
        .select(columns)
        .eq("parent_id", parent_id)
        .order("date", desc=True)
        .limit(days)
    )
    return response.data[::-1]


@router.get("/{parent_id}/trends/mini")
async def mini_trends(
    parent_id: str, user_id: UserId, days: Annotated[int, Query(ge=1, le=90)] = 7
) -> list[dict]:
    columns = "date, report_state, coverage_score, raw_report, coverage_report"
    return [mini_trend(row) for row in await _metrics(parent_id, user_id, columns, days)]


@router.get("/{parent_id}/trends")
async def trends(
    parent_id: str, user_id: UserId, days: Annotated[int, Query(ge=1, le=365)] = 30
) -> list[dict]:
    columns = (
        "date, mood_score, nutrition_score, medication_score, sleep_score, "
        "concerns_count, vitality_score, raw_report"
    )
    return await _metrics(parent_id, user_id, columns, days)
