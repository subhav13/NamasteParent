"""A second model reads the same photo of a prescription, and our own code compares the two.

`POST /v2/chat/completions` with an image and a strict JSON schema, built to
https://docs.sarvam.ai/api-reference/chat/chat-completions-v2. Not yet tried with a key:
`scripts/check_second_reader_live.py` is how the maintainer does that.

It is never told what Document AI read: the prompt is fixed, and the photo is all it gets. It may
flag a difference, and never decides one (`comparison.py`, and the family). One request, never
retried: a second try is billed again. Whatever goes wrong, the family still has the first
reading, and the screen says why there is only one. The photo and the answer are never logged.
"""

import asyncio
import base64
import io
import json
from dataclasses import dataclass

import httpx
from PIL import ExifTags, Image, ImageOps
from pydantic import BaseModel, ValidationError

from app.logger import logger
from config import settings

# The models Token Factory offers that read pictures. Gemma answers without thinking aloud, so a
# page has a ceiling to its cost. GLM always thinks, and is asked to think as little as it can.
MODELS = {"gemma4": {}, "glm5.3-flash": {"reasoning_effort": "low"}}
TIMEOUT_SECONDS = 20
# Sarvam refuses a request body over 10 MB, the picture inside it included.
MAX_REQUEST_BYTES = 10_485_760
MAX_TOKENS = 4096  # includes a thinking model's thinking
MAX_ROWS = 40  # as for Document AI
MAX_TURNED_PIXELS = 50_000_000  # a larger picture is not opened up in memory to be turned
FIELDS = ("name", "strength", "frequency", "food", "duration")

PROMPT = (
    "This is a photograph of a doctor's prescription from India. List every medicine prescribed, "
    "one entry each, in the order they are written. Copy each value exactly as it is written on "
    "the page. Do not correct a spelling, expand a short form, translate or guess. The name is the "
    "medicine alone, without its strength or a form such as Tab or Cap. Where the page does not "
    "say something, give an empty string. Leave out a line whose name you cannot read."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "medicines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {name: {"type": "string"} for name in FIELDS},
                "required": list(FIELDS),
                "additionalProperties": False,
            },
        }
    },
    "required": ["medicines"],
    "additionalProperties": False,
}

# Why there is only one reading. The family is told which.
PDF, TOO_LARGE, LATE, FAILED = "pdf", "too_large", "late", "failed"
# Kept with a document until the second reading is in. No family is shown it.
WAITING = "waiting"


class _Medicine(BaseModel):
    name: str
    strength: str
    frequency: str
    food: str
    duration: str


class _Answer(BaseModel):
    medicines: list[_Medicine]


class _Message(BaseModel):
    content: str


class _Choice(BaseModel):
    finish_reason: str
    message: _Message


class _Completion(BaseModel):
    """The parts of a `CreateChatCompletionV2Response` that are read."""

    choices: list[_Choice]


@dataclass(frozen=True)
class Reading:
    """What the second reader saw, or why it saw nothing. Kept with the document."""

    by: str
    medicines: list[dict] | None = None
    why_not: str | None = None

    def kept(self) -> dict:
        return {"by": self.by, "medicines": self.medicines, "why_not": self.why_not}


def upright(document: bytes, media_type: str) -> bytes:
    """The photo the right way up. A phone held upright usually saves a sideways picture and a note
    of how to turn it. Document AI is asked to turn the page (`auto_orient`), so this reader gets it
    turned too. A picture with no such note, or one that cannot be opened, is sent as it is.
    """
    try:
        with Image.open(io.BytesIO(document)) as picture:
            turned = picture.getexif().get(ExifTags.Base.Orientation, 1) != 1
            if not turned or picture.width * picture.height > MAX_TURNED_PIXELS:
                return document
            out = io.BytesIO()
            saved_as = "JPEG" if media_type == "image/jpeg" else "PNG"
            ImageOps.exif_transpose(picture).save(out, saved_as, quality=92)
        return out.getvalue()
    except Exception as e:  # the reader may still make something of the picture as it is
        logger.warning(f"[Second reader] The photo was not turned ({type(e).__name__}).")
        return document


def request_body(document: bytes, media_type: str, model: str) -> bytes:
    """The exact bytes sent: the fixed prompt, the photo, and the shape the answer must have."""
    picture = f"data:{media_type};base64,{base64.b64encode(document).decode()}"
    body = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {"type": "image_url", "image_url": {"url": picture, "detail": "high"}},
                ],
            }
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "prescription", "strict": True, "schema": SCHEMA},
        },
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        **MODELS[model],
    }
    return json.dumps(body).encode()


async def read(document: bytes, media_type: str) -> Reading:
    """One reading of one photo. It never raises: a failure is a reading with a reason."""
    model = settings.SARVAM_SECOND_READER_MODEL
    if not media_type.startswith("image/"):
        return Reading(model, why_not=PDF)
    try:
        picture = await asyncio.to_thread(upright, document, media_type)
        body = request_body(picture, media_type, model)
        if len(body) > MAX_REQUEST_BYTES:
            return Reading(model, why_not=TOO_LARGE)
        async with asyncio.timeout(TIMEOUT_SECONDS):
            async with httpx.AsyncClient(timeout=None) as client:
                response = await client.post(
                    settings.SARVAM_SECOND_READER_URL,
                    headers={
                        "api-subscription-key": settings.SARVAM_API_KEY,
                        "Content-Type": "application/json",
                    },
                    content=body,
                )
        response.raise_for_status()
        return Reading(model, medicines=_rows(response.content))
    except TimeoutError:
        logger.warning("[Second reader] No answer in time.")
        return Reading(model, why_not=LATE)
    except httpx.HTTPStatusError as e:
        logger.warning(f"[Second reader] Sarvam returned {e.response.status_code}.")
    except (httpx.HTTPError, ValueError, ValidationError) as e:
        logger.warning(f"[Second reader] No reading from Sarvam ({type(e).__name__}).")
    except Exception as e:  # the upload must not fail because the second look did
        logger.warning(f"[Second reader] Stopped ({type(e).__name__}).")
    return Reading(model, why_not=FAILED)


def _rows(content: bytes) -> list[dict]:
    """The medicines in the answer. An answer cut short is no answer: rows may be missing."""
    completion = _Completion.model_validate_json(content)
    choice = completion.choices[0] if completion.choices else None
    if not choice or choice.finish_reason != "stop":
        raise ValueError("the answer was cut short or empty")
    answer = _Answer.model_validate_json(choice.message.content)
    return [medicine.model_dump() for medicine in answer.medicines[:MAX_ROWS]]
