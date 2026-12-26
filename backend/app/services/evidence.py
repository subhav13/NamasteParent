"""In the parent's own words: which line of theirs says each worry in a call's note.

The note is written by a model, in English. Here Sarvam's Decisions model is asked, of each
worry, which one of the parent's lines says it, or none. Each line is offered with the
companion's words before it, so that "yes" can be understood. The model answers with a line's
number and never with words, and only the parent's lines can be chosen, so a quote cannot be
invented: it is read from the saved transcript by that number. Nobody waits for this, and
without an answer the note stays exactly as it was.
"""

from typing import Any, NamedTuple

import httpx

from app import database
from app.logger import logger
from app.services import decisions
from config import settings

# How sure the model must be that they said it at all before a line is shown as theirs. Not yet
# measured: Sarvam's documentation says to set it from one's own data, which
# check_decisions_live.py prints.
SURE = 0.7
TIMEOUT_SECONDS = 10
MAX_WORRIES = 10
MAX_LINES = 254  # a question takes 255 options, and "none" is one
PARENT = "User: "  # as the transcript marks the parent's lines
COMPANION = "Assistant: "
NONE = "none"


class Answer(NamedTuple):
    line: int | None  # the parent's likeliest line
    said: float  # that they said it on one line or another
    share: float  # that it was this line


def worries(note: dict[str, Any]) -> list[str]:
    """What the family is shown as a worry: the note's concerns and difficulties."""
    listed = [*(note.get("concerns") or []), *(note.get("mobility_issues") or [])]
    return list(dict.fromkeys(w for w in listed if isinstance(w, str) and w.strip()))[:MAX_WORRIES]


def parent_lines(transcript: str) -> dict[str, int]:
    """The parent's lines, keyed by the option that stands for each: its number in the transcript."""
    numbered = [
        (number, line)
        for number, line in enumerate((transcript or "").split("\n"))
        if line.startswith(PARENT) and line.removeprefix(PARENT).strip()
    ]
    return {f"line_{number}": number for number, _ in numbered[:MAX_LINES]}


def wanted(transcript: str, note: dict[str, Any]) -> bool:
    return bool(
        settings.NOTE_EVIDENCE
        and decisions.is_set_up()
        and worries(note)
        and parent_lines(transcript)
    )


def _offered(lines: list[str], number: int) -> str:
    """A line of the parent's as it is offered: after what it answered, where it answered."""
    before = (line for line in reversed(lines[:number]) if line.startswith(COMPANION))
    asked = next(before, "").removeprefix(COMPANION)
    said = f'the parent said: "{lines[number].removeprefix(PARENT)}"'
    return f'Asked "{asked}", {said}' if asked else said[0].upper() + said[1:]


def _question(worry: str, lines: list[str], options: dict[str, int]) -> dict:
    return {
        "type": "choice",
        "instructions": (
            "A note about this phone call, written for the parent's family, lists this worry: "
            f'"{worry}". In which one of these did the parent state it, in their own words or by '
            "agreeing to what they were asked?"
        ),
        "criteria": {key: _offered(lines, number) for key, number in options.items()}
        | {NONE: "In none of these does the parent state this worry or agree to it."},
    }


async def ask_about(transcript: str, asked: list[str]) -> dict[str, Answer]:
    """For each worry, the parent's likeliest line and how sure the model was."""
    lines = transcript.split("\n")
    options = parent_lines(transcript)
    questions = {f"worry_{i}": _question(w, lines, options) for i, w in enumerate(asked)}
    async with httpx.AsyncClient() as client:
        answers = await decisions.ask(client, transcript, questions, timeout=TIMEOUT_SECONDS)
    chosen = {}
    for index, worry in enumerate(asked):
        probabilities = answers[f"worry_{index}"].probabilities
        shares = {key: p for key, p in probabilities.items() if key in options}
        best = max(shares, key=shares.__getitem__, default=None)
        # Said on one line or another: what is not "none". A worry spoken of twice is shared
        # between two lines, so no one line's share says whether they said it.
        said = min(sum(shares.values()), 1 - probabilities.get(NONE, 0.0))
        chosen[worry] = Answer(options.get(best), said, shares.get(best, 0.0))
    return chosen


async def find(transcript: str, note: dict[str, Any]) -> list[dict]:
    """One entry per worry. A line of None means it was not found in the parent's words."""
    chosen = await ask_about(transcript, worries(note))
    return [
        {"concern": worry, "line": answer.line if answer.said >= SURE else None}
        for worry, answer in chosen.items()
    ]


async def after_call(log: dict[str, Any]) -> None:
    """Add the parent's words to a saved call. Never raises: the call is already saved."""
    note = dict(log.get("extracted_data") or {})
    if not note.pop("evidence_pending", False):
        return
    try:
        note["evidence"] = await find(log["transcript"], note)
    except Exception as e:
        logger.warning(f"[Evidence] Call {log['id']} has none ({type(e).__name__}).")
    try:
        # Written either way: the dashboard waits only while this says a check is coming.
        await database.with_retries(
            lambda: database.execute(
                database.table("call_logs")
                .update({"extracted_data": note})
                .eq("id", log["id"])
                .eq("status", "completed")
            )
        )
    except Exception as e:
        logger.warning(f"[Evidence] Could not save for call {log['id']} ({type(e).__name__}).")
