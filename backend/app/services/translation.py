"""What a family member asked Sarvam for, counted against their account's daily allowance:
translations, sentences spoken and Latin letters. Each is billed by the character."""

import asyncio

from fastapi import HTTPException

from app import database
from app.logger import logger
from app.services import sarvam_translate
from config import settings

LIMIT_REACHED = "You have used today's translation allowance. It starts again at midnight UTC."


async def on_request(user_id: str, texts: list[str], source: str, target: str) -> list[str]:
    """Raises 429 over the allowance, and 503 when Sarvam cannot do it."""
    if source == target:
        return texts
    if not sarvam_translate.is_set_up():
        raise HTTPException(status_code=503, detail=sarvam_translate.NOT_SET_UP)
    await charge(user_id, sum(map(len, texts)))
    try:
        return await translate_all(texts, source, target)
    except sarvam_translate.TranslationFailed as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


async def charge(user_id: str, characters: int, over: str = LIMIT_REACHED) -> None:
    """Raises 429 over the day's allowance. Counted before anything is sent, so that requests
    made at once cannot pass the limit together."""
    try:
        allowed = await database.take_translation_allowance(
            user_id, characters, settings.MAX_DAILY_TRANSLATED_CHARS_PER_USER
        )
    except database.DatabaseError as e:
        logger.error(f"[Translate] Allowance check failed with database code {e.code}.")
        raise HTTPException(status_code=503, detail=sarvam_translate.BUSY) from e
    if not allowed:
        raise HTTPException(status_code=429, detail=over)


async def translate_all(texts: list[str], source: str, target: str) -> list[str]:
    return await asyncio.gather(
        *(sarvam_translate.translate(text, source, target) for text in texts)
    )
