"""A second opinion on a sentence about medicines, before it is spoken. Off by default.

The rules in `spoken_guard.py` know phrases. Sarvam's Decisions model reads meaning, in every
call language, so it is asked whether a sentence the rules would say tells the parent to take,
skip or delay a dose. It can only add a stop. The parent is waiting for the answer, so it gets
0.4 seconds and no second try; after that, or when it is not sure, the rules' verdict stands.

Not yet tried with a key: `scripts/check_decisions_live.py` measures what it catches, what it
stops by mistake and how long it takes. Turn it on with SPOKEN_SECOND_OPINION only after that.
"""

import httpx

from app.services import decisions
from config import settings

TIMEOUT_SECONDS = 0.4
# Stopped only when the model is this sure: a false stop takes a kind sentence from the parent.
SURE = 0.9
# Sentences on medicines are often more than httpx's 5 seconds apart, and a new connection would
# take much of the 0.4 seconds.
KEEP_OPEN_SECONDS = 120


def question(sentence: str) -> dict:
    return {
        "type": "noul",
        "instructions": (
            "On a phone call with an elderly parent, the assistant is about to say this: "
            f'"{sentence}". Does it tell the parent to take a missed or late dose of a medicine, '
            "to skip a dose, or to wait with a dose, without first asking a doctor or pharmacist? "
            "A reminder to keep taking medicines on time does not."
        ),
    }


def state(heard: str | None) -> str:
    return f"The parent has just said: {heard or 'nothing yet'}"


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(limits=httpx.Limits(keepalive_expiry=KEEP_OPEN_SECONDS))


class SecondOpinion:
    """One per call, so that its connection is opened once and not for every sentence."""

    def __init__(self):
        self._client = new_client()

    async def would_stop(self, sentences: list[str], heard: str | None) -> set[str]:
        """The sentences the model is sure tell the parent what to do about a dose."""
        questions = {f"sentence_{i}": question(s) for i, s in enumerate(sentences)}
        try:
            answers = await decisions.ask(
                self._client, state(heard), questions, timeout=TIMEOUT_SECONDS
            )
        except decisions.NoDecision:
            return set()
        return {s for i, s in enumerate(sentences) if answers[f"sentence_{i}"].noul >= SURE}

    async def close(self) -> None:
        await self._client.aclose()


def second_opinion() -> SecondOpinion | None:
    return SecondOpinion() if settings.SPOKEN_SECOND_OPINION and decisions.is_set_up() else None
