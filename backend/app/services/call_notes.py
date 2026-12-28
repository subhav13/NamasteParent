"""A check-in note, its summary and worries, in the family's reading language.

Notes are written in English. A translation is made once, saved beside the call and read from
the database after that.
"""

import re
from typing import Any

from app import database
from app.logger import logger
from app.services import sarvam_translate, translation
from app.voice.bounded import signal
from config import settings

SOURCE = "en-IN"
UNVERIFIED = "Medicines not verified. Please check with your parent."


FOLLOW_UP = "Please check a reported concern with your parent"
URGENT = "Urgent follow-up needed for a reported concern"
PRECAUTION = "Asha gave a safety reminder as a precaution. Please check with your parent"
EMERGENCY = "Emergency reported. Urgent follow-up needed now"


def medicine_text(text: str, names=()) -> bool:
    """Notes are in English. Check unnamed claims as well as medicine names."""
    text = re.sub(r"\btea without sugar\b", "tea", text, flags=re.I)
    return signal(text, names) or bool(re.search(
        r"\b(?:took (?:it|them|everything|both|all)|taken|has had it|had them all|dose done)\b", text, re.I))


def _translated(log: dict, texts: list[str]) -> list[str]:
    # Keep the warning outside the translation model. It must not reverse a negation.
    if not log["summary"].endswith(UNVERIFIED):
        return texts
    return [log["summary"], *(log.get("extracted_data") or {}).get("concerns", [])]


def _note(log: dict[str, Any]) -> list[str]:
    """The summary, then each worry, cut to what the model accepts."""
    if log["summary"].endswith(UNVERIFIED):
        return _translated(log, [])
    concerns = (log.get("extracted_data") or {}).get("concerns") or []
    longest = sarvam_translate.MAX_CHARS[settings.SARVAM_TRANSLATE_MODEL]
    return [t[:longest] for t in [log["summary"], *concerns] if isinstance(t, str) and t.strip()]


async def _save(log_id: str, language: str, texts: list[str]) -> dict[str, Any]:
    saved = {"language": language, "summary": texts[0], "concerns": list(texts[1:])}
    try:
        await database.execute(
            database.table("call_translations").upsert(
                {"call_log_id": log_id, **saved}, "call_log_id, language"
            )
        )
    except database.DatabaseError as e:
        # Still worth showing: it has been paid for.
        logger.warning(f"[Translate] Could not save a note (database code {e.code}).")
    return saved


async def requested(user_id: str, log: dict[str, Any], language: str) -> dict[str, Any]:
    """The saved translation, or one made now and counted against the reader's allowance."""
    note = _note(log)
    if language == SOURCE or log["summary"].endswith(UNVERIFIED):
        return {"language": SOURCE, "summary": note[0], "concerns": note[1:]}
    found = await database.execute(
        database.table("call_translations")
        .select("language, summary, concerns")
        .eq("call_log_id", log["id"])
        .eq("language", language)
    )
    if found.data:
        return found.data[0]
    texts = await translation.on_request(user_id, note, SOURCE, language)
    return await _save(log["id"], language, _translated(log, texts))


async def after_call(user_id: str, log: dict[str, Any]) -> None:
    """Translate a finished call's note for its family. Never raises: the call is already saved,
    and the dashboard can ask again. Not counted against the allowance."""
    try:
        language = await database.get_reading_language(user_id)
        if language == SOURCE or log["summary"].endswith(UNVERIFIED) or not sarvam_translate.is_set_up():
            return
        note = _note(log)
        texts = await translation.translate_all(note, SOURCE, language)
        await _save(log["id"], language, _translated(log, texts))
    except Exception as e:
        logger.warning(f"[Translate] A check-in note was not translated ({type(e).__name__}).")
