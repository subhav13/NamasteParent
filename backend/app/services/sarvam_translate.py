"""Sarvam Translate: check-in notes into a family's language, and their words into a parent's."""

import httpx

from app.logger import logger
from config import settings

TIMEOUT_SECONDS = 10
# Mayura can sound like everyday speech; sarvam-translate only has the formal register.
MODES = {"mayura:v1": "modern-colloquial", "sarvam-translate:v1": "formal"}
# The longest input each model takes.
MAX_CHARS = {"mayura:v1": 1000, "sarvam-translate:v1": 2000}

NOT_SET_UP = "Translation is not set up on this server."
BUSY = "Translation is busy. Please try again in a minute."
UNAVAILABLE = "Translation is not available right now."


class TranslationFailed(RuntimeError):
    """The message is safe to show the family."""


def is_set_up() -> bool:
    return bool(settings.SARVAM_API_KEY)


async def translate(text: str, source: str, target: str) -> str:
    """One request, never retried. Neither the text nor the answer is ever logged."""
    if source == target:
        return text
    if not is_set_up():
        raise TranslationFailed(NOT_SET_UP)
    model = settings.SARVAM_TRANSLATE_MODEL
    body = {
        "input": text,
        "source_language_code": source,
        "target_language_code": target,
        "model": model,
        "mode": MODES[model],
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(
                settings.SARVAM_TRANSLATE_URL,
                headers={"api-subscription-key": settings.SARVAM_API_KEY},
                json=body,
            )
    except httpx.HTTPError as e:
        logger.warning(f"[Translate] No answer from Sarvam ({type(e).__name__}).")
        raise TranslationFailed(BUSY) from e
    status = response.status_code
    if status != 200:
        logger.warning(f"[Translate] Sarvam returned {status}.")
        # Waiting helps with a rate limit or a fault there, not with a refused request.
        raise TranslationFailed(BUSY if status == 429 or status >= 500 else UNAVAILABLE)
    try:
        translated = response.json()["translated_text"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        translated = ""
    if not translated:
        logger.warning("[Translate] Sarvam's answer had no translation.")
        raise TranslationFailed(BUSY)
    return translated
