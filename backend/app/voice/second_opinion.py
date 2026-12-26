"""A second opinion on a sentence about medicines, before it is spoken. Off by default.

The rules in `spoken_guard.py` know phrases. Sarvam's Decisions model reads meaning, in every
call language, so it is asked whether a sentence the rules would say tells the parent to take,
skip or delay a dose. It can only add a stop. The parent is waiting for the answer, so it is
waited for 0.4 seconds and not asked again; after that, or when it is not sure, the rules'
verdict stands.

Not yet tried with a key: `scripts/check_decisions_live.py` measures what it catches, what it
stops by mistake and how long it takes. Turn it on with SPOKEN_SECOND_OPINION only after that.
"""

import asyncio

import httpx

from app.logger import logger
from app.services import decisions
from config import settings

# How long the parent waits for the answer.
TIMEOUT_SECONDS = 0.4
# How long the request is then left to finish: cancelled, it would take its connection with it,
# and the next sentence would have to open a new one inside its own 0.4 seconds.
REQUEST_SECONDS = 5
# Stopped only when the model is this sure: a false stop takes a kind sentence from the parent.
SURE = 0.9
# Sentences on medicines are often more than httpx's 5 seconds apart, and a new connection would
# take much of the 0.4 seconds.
KEEP_OPEN_SECONDS = 120


def question(sentence: str, took_more: bool = False) -> dict:
    if took_more:  # holding back is now the right advice, so it is not asked about
        asked = (
            "The parent has had more of a medicine than they were told to. Does it tell them to "
            "take a dose, or any more, without first asking a doctor or pharmacist? Telling them "
            "to wait or to take no more does not."
        )
    else:
        asked = (
            "Does it tell the parent to take a missed or late dose of a medicine, to skip a "
            "dose, or to wait with a dose, without first asking a doctor or pharmacist? A "
            "reminder to keep taking medicines on time does not."
        )
    return {
        "type": "noul",
        "instructions": (
            "On a phone call with an elderly parent, the assistant is about to say this: "
            f'"{sentence}". {asked}'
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
        self._running: set[asyncio.Task] = set()

    def _start(self, request) -> asyncio.Task:
        task = asyncio.create_task(request)
        self._running.add(task)
        task.add_done_callback(self._finished)
        return task

    def _finished(self, task: asyncio.Task) -> None:
        self._running.discard(task)
        if not task.cancelled():
            task.exception()  # read, so that a late failure is not reported as never seen

    def warm(self) -> None:
        """Open the connection before a sentence needs it. It asks nothing, so it costs nothing."""
        self._start(
            self._client.head(
                settings.SARVAM_DECISIONS_URL,
                headers={"api-subscription-key": settings.SARVAM_API_KEY},
                timeout=REQUEST_SECONDS,
            )
        )

    async def settle(self) -> None:
        """Wait for what was left running."""
        await asyncio.gather(*list(self._running), return_exceptions=True)

    async def answered(
        self, sentences: list[str], heard: str | None, took_more: bool = False
    ) -> set[str] | None:
        """The sentences the model is sure tell the parent what to do about a dose, or None
        where no usable answer came in time."""
        questions = {f"sentence_{i}": question(s, took_more) for i, s in enumerate(sentences)}
        request = self._start(
            decisions.ask(self._client, state(heard), questions, timeout=REQUEST_SECONDS)
        )
        # `wait`, not `wait_for`: the request is left running when we stop waiting for it.
        done, _ = await asyncio.wait({request}, timeout=TIMEOUT_SECONDS)
        if not done:
            logger.warning("[Decisions] No answer in time.")
            return None
        if problem := request.exception():  # whatever it is, the rules' verdict stands
            if not isinstance(problem, decisions.NoDecision):  # that one is logged where raised
                logger.warning(f"[Decisions] Could not ask ({type(problem).__name__}).")
            return None
        answers = request.result()
        return {s for i, s in enumerate(sentences) if answers[f"sentence_{i}"].noul >= SURE}

    async def would_stop(
        self, sentences: list[str], heard: str | None, took_more: bool = False
    ) -> set[str]:
        return await self.answered(sentences, heard, took_more) or set()

    async def close(self) -> None:
        for task in list(self._running):
            task.cancel()
        await self.settle()
        await self._client.aclose()


def second_opinion() -> SecondOpinion | None:
    return SecondOpinion() if settings.SPOKEN_SECOND_OPINION and decisions.is_set_up() else None
