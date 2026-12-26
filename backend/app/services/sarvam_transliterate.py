"""Sarvam Transliterate: their language in the letters the family types in.

`POST /transliterate`, built to
https://docs.sarvam.ai/api-reference-docs/text/transliterate-text. Not yet tried with a key.
Where it fails, the line in Latin letters is left out and nothing else changes.
"""

import httpx

from app.logger import logger
from config import settings

TIMEOUT_SECONDS = 10
MAX_CHARS = 1000
TARGET = "en-IN"  # Latin letters, as people type: "main office ja raha hun"

NOT_SET_UP = "Latin letters are not set up on this server."
BUSY = "Latin letters are not available right now."


class TransliterationFailed(RuntimeError):
    """The message is safe to show the family."""


def is_set_up() -> bool:
    return bool(settings.SARVAM_API_KEY)


async def transliterate(text: str, source: str) -> str:
    """One request, never retried. Neither the text nor the answer is ever logged."""
    body = {"input": text, "source_language_code": source, "target_language_code": TARGET}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(
                settings.SARVAM_TRANSLITERATE_URL,
                headers={"api-subscription-key": settings.SARVAM_API_KEY},
                json=body,
            )
        response.raise_for_status()
        written = response.json()["transliterated_text"].strip()
    except httpx.HTTPStatusError as e:
        logger.warning(f"[Transliterate] Sarvam returned {e.response.status_code}.")
        raise TransliterationFailed(BUSY) from e
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as e:
        logger.warning(f"[Transliterate] No answer from Sarvam ({type(e).__name__}).")
        raise TransliterationFailed(BUSY) from e
    if not written:
        logger.warning("[Transliterate] Sarvam's answer was empty.")
        raise TransliterationFailed(BUSY)
    return written
