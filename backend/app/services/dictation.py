"""Sarvam Dictate: a voice note of the family's, turned into a question for the next call.

`POST /v2/dictate`, built to https://docs.sarvam.ai/api-reference/dictate/clip. Not yet tried
with a key: `scripts/check_dictate_live.py` is how the maintainer does that.

One request, never retried: a repeated clip is billed again. What Dictate hears is checked by
`questions.py` and shown to the family, who confirm one text. Neither the audio nor anything
heard is ever logged, and the audio is not kept.
"""

import asyncio
import json
import re
from dataclasses import dataclass

import httpx
from pydantic import BaseModel

from app import languages
from app.logger import logger
from config import settings

# Sarvam refuses a clip over 30 seconds. The page stops recording before that.
MAX_SECONDS = 25
MAX_BYTES = 5_000_000  # 25 seconds as WAV in stereo, the largest a browser would send
# What a browser records, by its own name for it, and the file name it is sent under.
FORMATS = {
    "audio/webm": "webm",
    "audio/mp4": "mp4",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/mpeg": "mp3",
    "audio/aac": "aac",
    "audio/x-m4a": "m4a",
}
TIMEOUT_SECONDS = 45  # the finishing step is given 45 seconds, by Sarvam's documentation
# A note counts this much of the day's allowance of characters: ₹0.25, which is what 30
# seconds cost at ₹0.50 a minute.
CHARGE_CHARS = 125
MAX_QUESTIONS = 2

NOT_SET_UP = "Voice notes are not set up on this server. Type your question instead."
BUSY = "Your voice note could not be read just now. Type your question instead."


class DictationFailed(RuntimeError):
    """The message is safe to show the family."""


class _Correction(BaseModel):
    heard: str
    wrote: str


class _Output(BaseModel):
    text: str | None
    degraded: str | None


class _Response(BaseModel):
    """The parts of a `DictateResponse` that are read."""

    transcript: str
    text: str
    corrections: list[_Correction]
    degraded: str | None
    output: _Output | None = None


@dataclass(frozen=True)
class Heard:
    transcript: str  # every word speech recognition heard
    text: str  # the finished version, or the transcript where finishing failed
    changed: list[tuple[str, str]]  # each name Dictate changed: what it heard, what it wrote
    questions: list[str]  # at most two, or none where Dictate gave no list


def is_set_up() -> bool:
    return bool(settings.SARVAM_API_KEY)


def _rules(language: str) -> str:
    spoken = languages.READING_LANGUAGES[language].name
    return (
        'Return JSON only, with one key "questions": a list of at most two strings. Each string is '
        "one question the speaker wants asked of their parent, as the speaker means it, in "
        f"{spoken}, the language spoken, in its own script. Keep the English words the speaker "
        "used. Do not add anything the speaker did not say. If there is no question to ask, return "
        '{"questions": []}.'
    )


def _listed(output: _Output | None) -> list[str]:
    """The questions, if Dictate gave exactly the JSON that was asked for."""
    if output is None or output.degraded or not output.text:
        return []
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", output.text.strip()))
    except ValueError:
        return []
    found = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(found, list) or not 0 < len(found) <= MAX_QUESTIONS:
        return []
    if not all(isinstance(question, str) and question.strip() for question in found):
        return []
    return [" ".join(question.split()) for question in found]


async def dictate(audio: bytes, media_type: str, language: str, names: list[str]) -> Heard:
    """One request, never retried. `names` are the parent's, the family member's and the
    confirmed medicines, so that each is spelled right. Nothing else is sent with the note.

    `media_type` is one of `FORMATS`, `language` one of the ten or English.
    """
    words = dict.fromkeys(name.strip()[:64] for name in names if name and name.strip())
    form = {
        "language_code": languages.with_or_in(language),
        "mode": "codemix",  # English words stay in English, as the calls hear them
        "vocabulary": json.dumps([{"word": word} for word in words], ensure_ascii=False),
        "output_rules": _rules(language),
        "model": settings.SARVAM_DICTATE_MODEL,
    }
    if not words:
        del form["vocabulary"]
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            # A redirect is not followed: by Sarvam's documentation it can point to `http://`.
            async with httpx.AsyncClient(timeout=None, follow_redirects=False) as client:
                response = await client.post(
                    settings.SARVAM_DICTATE_URL,
                    headers={"api-subscription-key": settings.SARVAM_API_KEY},
                    data=form,
                    files={"file": (f"note.{FORMATS[media_type]}", audio, media_type)},
                )
        response.raise_for_status()
        answer = _Response.model_validate_json(response.content)
    except httpx.HTTPStatusError as e:
        logger.warning(f"[Dictate] Sarvam returned {e.response.status_code}.")
        raise DictationFailed(BUSY) from e
    except (TimeoutError, httpx.HTTPError, ValueError) as e:
        logger.warning(f"[Dictate] No answer from Sarvam ({type(e).__name__}).")
        raise DictationFailed(BUSY) from e
    finished = answer.degraded is None
    return Heard(
        transcript=answer.transcript.strip(),
        text=" ".join(answer.text.split()),
        changed=[(fix.heard, fix.wrote) for fix in answer.corrections if fix.heard != fix.wrote],
        questions=_listed(answer.output) if finished else [],
    )
