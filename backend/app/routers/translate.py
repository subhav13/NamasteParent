"""Say something in another language. Nothing typed here is stored."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app import database
from app.dependencies import get_current_user_id
from app.logger import logger
from app.schemas import TranslateRequest, Translation
from app.services import sarvam_translate
from config import settings

router = APIRouter(tags=["translate"])

LIMIT_REACHED = "You have used today's translation allowance. It starts again at midnight UTC."


@router.post("/translate")
async def translate(
    payload: TranslateRequest, user_id: Annotated[str, Depends(get_current_user_id)]
) -> Translation:
    text, source, target = payload.text, payload.source_language, payload.target_language
    if source == target:
        return Translation(translated_text=text)
    if not sarvam_translate.is_set_up():
        raise HTTPException(status_code=503, detail=sarvam_translate.NOT_SET_UP)
    # Counted before sending, so that requests sent at once cannot pass the limit together.
    try:
        allowed = await database.take_translation_allowance(
            user_id, len(text), settings.MAX_DAILY_TRANSLATED_CHARS_PER_USER
        )
    except database.DatabaseError as e:
        logger.error(f"[Translate] Allowance check failed with database code {e.code}.")
        raise HTTPException(status_code=503, detail=sarvam_translate.BUSY) from e
    if not allowed:
        raise HTTPException(status_code=429, detail=LIMIT_REACHED)
    try:
        return Translation(
            translated_text=await sarvam_translate.translate(text, source, target)
        )
    except sarvam_translate.TranslationFailed as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
