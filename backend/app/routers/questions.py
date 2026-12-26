"""The family's own questions for the next call: a voice note heard, one text confirmed."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app import database
from app.dependencies import check_subscription, get_current_user_id
from app.schemas import FamilyQuestion, HeardNote, NewQuestion, ReadingLanguage
from app.services import dictation, parent_service, questions

router = APIRouter(prefix="/parents/{parent_id}/questions", tags=["questions"])

UserId = Annotated[str, Depends(get_current_user_id)]
TOO_LARGE = f"That recording is too long. Keep it under {dictation.MAX_SECONDS} seconds."
NOT_AUDIO = "That kind of recording cannot be read. Type your question instead."


async def _own_parent(parent_id: str, user_id: UserId) -> dict:
    return await parent_service.owned_parent(parent_id, user_id)


OwnParent = Annotated[dict, Depends(_own_parent)]


async def _note(request: Request) -> tuple[bytes, str]:
    """The recording and its kind, given up on as soon as it is too large."""
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type not in dictation.FORMATS:
        raise HTTPException(status_code=415, detail=NOT_AUDIO)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > dictation.MAX_BYTES:
            raise HTTPException(status_code=413, detail=TOO_LARGE)
    if not body:
        raise HTTPException(status_code=422, detail="Nothing was recorded.")
    return bytes(body), media_type


@router.get("")
async def list_questions(parent: OwnParent) -> list[FamilyQuestion]:
    return await questions.listing(parent)


@router.post("/note", dependencies=[Depends(check_subscription)])
async def hear_note(
    request: Request, parent: OwnParent, user_id: UserId, language: ReadingLanguage
) -> HeardNote:
    if not dictation.is_set_up():
        raise HTTPException(status_code=503, detail=dictation.NOT_SET_UP)
    audio, media_type = await _note(request)
    return await questions.hear(parent, user_id, audio, media_type, language)


@router.post("", status_code=201, dependencies=[Depends(check_subscription)])
async def add_question(payload: NewQuestion, parent: OwnParent) -> FamilyQuestion:
    return await questions.add(parent, payload.text, payload.language, payload.heard)


@router.delete("/{question_id}", status_code=204)
async def remove_question(question_id: str, parent: OwnParent) -> None:
    await database.remove_family_question(parent["id"], question_id)
