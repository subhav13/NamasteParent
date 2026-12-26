"""Sarvam's Decisions API: a model that answers a question with probabilities and writes nothing.

`POST /v2/systemone`, built to https://docs.sarvam.ai/api/token-factory/decisions-api. Not yet
tried with a key: `scripts/check_decisions_live.py` is how the maintainer does that.

One request, never retried, with one limit on the whole of it. What cannot be read as the
documented answer to exactly what was asked is no answer: callers carry on without one.
"""

import asyncio
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, Field

from app.logger import logger
from config import settings

Probability = Annotated[float, Field(ge=0, le=1)]


class NoDecision(RuntimeError):
    """Sarvam gave no usable answer."""


class YesNo(BaseModel):
    """A `noul` answer: how likely it is that the answer is yes."""

    type: Literal["noul"]
    noul: Probability


class Choice(BaseModel):
    type: Literal["choice"]
    choice: str
    probabilities: dict[str, Probability]


class _Response(BaseModel):
    answers: dict[str, Annotated[YesNo | Choice, Field(discriminator="type")]]


def is_set_up() -> bool:
    return bool(settings.SARVAM_API_KEY)


def _fits(question: dict, answer: YesNo | Choice) -> bool:
    if answer.type != question["type"]:
        return False
    if isinstance(answer, YesNo):
        return True
    options = set(question["criteria"])
    return answer.choice in answer.probabilities and set(answer.probabilities) <= options


async def ask(
    client: httpx.AsyncClient, state: str, questions: dict[str, dict], *, timeout: float
) -> dict[str, YesNo | Choice]:
    """An answer to every question, or NoDecision. Neither side is ever logged."""
    body = {"model": settings.SARVAM_DECISION_MODEL, "state": state, "questions": questions}
    try:
        async with asyncio.timeout(timeout):
            response = await client.post(
                settings.SARVAM_DECISIONS_URL,
                headers={"api-subscription-key": settings.SARVAM_API_KEY},
                json=body,
                timeout=None,  # the one limit above covers connecting, sending and reading
            )
        response.raise_for_status()
        answers = _Response.model_validate_json(response.content).answers
        if not all(key in answers and _fits(asked, answers[key]) for key, asked in questions.items()):
            raise NoDecision
    except httpx.HTTPStatusError as e:
        logger.warning(f"[Decisions] Sarvam returned {e.response.status_code}.")
        raise NoDecision from e
    except (TimeoutError, httpx.HTTPError, ValueError, NoDecision) as e:
        logger.warning(f"[Decisions] No answer from Sarvam ({type(e).__name__}).")
        raise NoDecision from e
    return answers
