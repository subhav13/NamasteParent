"""Sarvam Document AI: what is written on a prescription or lab report, as fields.

It works in jobs: submit a document, then ask how it is going. Nothing read here is ever
logged, and nothing read here reaches a call until a family member has confirmed it.
"""

import json
from dataclasses import dataclass
from typing import Any

import httpx

from app.logger import logger
from config import settings

SUBMIT_TIMEOUT_SECONDS = 60  # the document travels with the request
CHECK_TIMEOUT_SECONDS = 15

NOT_SET_UP = "Reading documents is not set up on this server."
BUSY = "Reading documents is busy. Please try again in a minute."
UNAVAILABLE = "Reading documents is not available right now."

EXTENSIONS = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}

_AS_PRINTED = "Exactly as printed. Null if it is not on the page; never guess."


def _text(description: str) -> dict:
    return {"type": "string", "description": f"{description} {_AS_PRINTED}"}


_FOLLOW_UP = {
    "follow_up_date": _text(
        "Date of the next visit, review or repeat test the document asks for. Not the date of "
        "this visit, sample or report."
    ),
    "follow_up_note": _text("What the next visit or test is for, in a few words."),
}


def _document(description: str, name: str, rows: str, columns: dict) -> dict:
    table = {
        "type": "array",
        "description": rows,
        "items": {"type": "object", "properties": columns},
    }
    return {
        "type": "object",
        "description": description,
        "properties": {name: table, **_FOLLOW_UP},
    }


# One for each kind of document: Sarvam's guide warns that a shared one mixes up their fields.
# Neither asks who the patient or the doctor is, so that is never stored.
SCHEMAS = {
    "prescription": _document(
        "A doctor's prescription.",
        "medicines",
        "Every medicine prescribed, one entry each, in the order they are listed.",
        {
            "name": _text(
                "Name of the medicine only, without its strength or a form such as Tab or Cap."
            ),
            "strength": _text("Strength or amount for one dose, such as 500 mg or 5 ml."),
            "frequency": _text(
                "How often or when to take it, such as 1-0-1, OD, BD, TDS, HS, SOS or twice daily."
            ),
            "food": _text("Whether to take it before or after food, such as AC, PC or after food."),
            "duration": _text("For how long to take it, such as 5 days or 1 month."),
        },
    ),
    "lab_report": _document(
        "A laboratory test report.",
        "tests",
        "Every test result, one entry each, in the order they are listed.",
        {
            "name": _text("Name of the test."),
            "value": _text("The measured result, without its unit."),
            "unit": _text("Unit of the result."),
            "range": _text("Normal or reference range."),
            "flag": _text("Mark beside the result, such as H, L, High or Low."),
        },
    ),
}


class DocumentFailed(RuntimeError):
    """The message is safe to show the family."""


@dataclass
class Reading:
    status: str  # reading, done or failed
    partial: bool = False
    result: dict[str, Any] | None = None
    annotations: dict[str, Any] | None = None


def is_set_up() -> bool:
    return bool(settings.SARVAM_API_KEY)


async def _request(method: str, path: str, *, timeout: float, retry: bool = False, **options):
    headers = {"api-subscription-key": settings.SARVAM_API_KEY, **options.pop("headers", {})}
    url = f"{settings.SARVAM_DOCUMENT_URL.rstrip('/')}{path}"
    for last in ([False, True] if retry else [True]):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.request(method, url, headers=headers, **options)
            break
        except httpx.HTTPError as e:
            logger.warning(f"[Documents] No answer from Sarvam ({type(e).__name__}).")
            if last:
                raise DocumentFailed(BUSY) from e
    status = response.status_code
    if status not in (200, 201):
        logger.warning(f"[Documents] Sarvam returned {status}.")
        # Waiting helps with a rate limit or a fault there, not with a refused request.
        raise DocumentFailed(BUSY if status == 429 or status >= 500 else UNAVAILABLE)
    try:
        return response.json()
    except ValueError as e:
        logger.warning("[Documents] Sarvam's answer was not JSON.")
        raise DocumentFailed(BUSY) from e


async def submit(document: bytes, media_type: str, kind: str, language: str, key: str) -> str:
    """The job's id. Sarvam answers a repeated `key` with the first job, so a lost answer is
    asked for again without paying twice."""
    if not is_set_up():
        raise DocumentFailed(NOT_SET_UP)
    # The family's own file name can hold a person's name, so it is not passed on.
    name = f"document.{EXTENSIONS[media_type]}"
    answer = await _request(
        "POST",
        "/job/extract",
        timeout=SUBMIT_TIMEOUT_SECONDS,
        retry=True,
        headers={"Idempotency-Key": key},
        files={"file": (name, document, media_type)},
        data={
            "schema": json.dumps(SCHEMAS[kind]),
            "language": language,
            "mode": settings.SARVAM_DOCUMENT_MODE,
            "auto_orient": "true",
        },
    )
    job_id = answer.get("job_id") if isinstance(answer, dict) else None
    if not isinstance(job_id, str) or not job_id:
        logger.warning("[Documents] Sarvam's answer had no job.")
        raise DocumentFailed(BUSY)
    return job_id


async def check(job_id: str) -> Reading:
    """How a job is going, with what was read once it is done."""
    path = f"/job/{job_id}"
    job = await _request("GET", f"{path}/status", timeout=CHECK_TIMEOUT_SECONDS)
    status = job.get("status")
    if status in ("failed", "rejected"):
        logger.warning(f"[Documents] A document could not be read ({status}).")
        return Reading("failed")
    if status not in ("completed", "partially_completed"):
        return Reading("reading")
    answer = await _request("GET", f"{path}/results", timeout=CHECK_TIMEOUT_SECONDS)
    result, annotations = answer.get("result"), answer.get("annotations")
    return Reading(
        "done",
        partial=status == "partially_completed",
        result=result if isinstance(result, dict) else {},
        annotations=annotations if isinstance(annotations, dict) else {},
    )
