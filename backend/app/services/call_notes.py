"""A check-in note, its summary and worries, in the family's reading language.

Notes are written in English. A translation is made once, saved beside the call and read from
the database after that.
"""

from typing import Any

from app import database
from app.logger import logger
from app.services import sarvam_translate, translation
from config import settings

SOURCE = "en-IN"


def _note(log: dict[str, Any]) -> list[str]:
    """The summary, then each worry, cut to what the model accepts."""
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
    if language == SOURCE:
        return {"language": SOURCE, "summary": note[0], "concerns": note[1:]}
    found = await database.execute(
        database.table("call_translations")
        .select("language, summary, concerns")
        .eq("call_log_id", log["id"])
        .eq("language", language)
    )
    if found.data:
        return found.data[0]
    return await _save(log["id"], language, await translation.on_request(user_id, note, SOURCE, language))


async def after_call(user_id: str, log: dict[str, Any]) -> None:
    """Translate a finished call's note for its family. Never raises: the call is already saved,
    and the dashboard can ask again. Not counted against the allowance."""
    try:
        language = await database.get_reading_language(user_id)
        if language == SOURCE or not sarvam_translate.is_set_up():
            return
        texts = await translation.translate_all(_note(log), SOURCE, language)
        await _save(log["id"], language, texts)
    except Exception as e:
        logger.warning(f"[Translate] A check-in note was not translated ({type(e).__name__}).")
