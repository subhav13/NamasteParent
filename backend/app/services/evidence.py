"""In the parent's own words: which line of theirs says each worry in a call's note, and which
says something for the family.

The note is written by a model, in English. Here Sarvam's Decisions model is asked, of each
worry, which one of the parent's lines says it, or none; of every call, in which line the parent
speaks of their family, so that the family can hear it from them; and, of each question the
family had the call ask (`questions.py`), which line of the companion's put it and which line of
the parent's answers it. Each of the parent's lines is offered with the companion's words before
it, so that "yes" can be understood. The model answers with a line's number and never with words,
and only the parent's lines can be quoted, so a quote cannot be invented: it is read from the
saved transcript by that number. Nobody waits for this, and without an answer the note stays
exactly as it was.
"""

from datetime import timedelta
from typing import Any, NamedTuple

import httpx

from app import database
from app.logger import logger
from app.services import decisions, questions
from app.services.call_notes import EMERGENCY, FOLLOW_UP, PRECAUTION, UNVERIFIED, URGENT, medicine_text
from app.utils.scheduling import parse_iso, utc_now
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
FAMILY = "family"
FAMILY_LINE = "family_line"  # where the note keeps it
# A check takes seconds. A mark older than this is one that was cut short.
PENDING_FOR = timedelta(minutes=10)


class Answer(NamedTuple):
    line: int | None  # the parent's likeliest line
    said: float  # that they said it on one line or another
    share: float  # that it was this line


def worries(note: dict[str, Any]) -> list[str]:
    """What the family is shown as a worry: the note's concerns and difficulties."""
    listed = [*(note.get("concerns") or []), *(note.get("mobility_issues") or [])]
    return list(dict.fromkeys(w for w in listed if isinstance(w, str) and w.strip()))[:MAX_WORRIES]


def _lines_of(transcript: str, who: str) -> dict[str, int]:
    """One speaker's lines, keyed by the option that stands for each: its number in the transcript."""
    numbered = [
        number
        for number, line in enumerate((transcript or "").split("\n"))
        if line.startswith(who) and line.removeprefix(who).strip()
    ]
    return {f"line_{number}": number for number in numbered[:MAX_LINES]}


def parent_lines(transcript: str) -> dict[str, int]:
    return _lines_of(transcript, PARENT)


def wanted(transcript: str) -> bool:
    return bool(settings.NOTE_EVIDENCE and decisions.is_set_up() and parent_lines(transcript))


def pending_mark() -> str:
    """What a note says while its check runs: since when."""
    return utc_now().isoformat()


def still_pending(mark: Any, created_at: str) -> bool:
    """Whether a check can still be running. A mark saved without its time goes by the call's."""
    if not mark:
        return False
    since = parse_iso(mark if isinstance(mark, str) else created_at)
    return since is not None and utc_now() - since < PENDING_FOR


def _offered(lines: list[str], number: int) -> str:
    """A line of the parent's as it is offered: after what it answered, where it answered."""
    before = (line for line in reversed(lines[:number]) if line.startswith(COMPANION))
    asked = next(before, "").removeprefix(COMPANION)
    said = f'the parent said: "{lines[number].removeprefix(PARENT)}"'
    return f'Asked "{asked}", {said}' if asked else said[0].upper() + said[1:]


def _choice(instructions: str, nothing: str, lines: list[str], options: dict[str, int]) -> dict:
    """A question whose only answers are the parent's lines, or none of them."""
    return {
        "type": "choice",
        "instructions": instructions,
        "criteria": {key: _offered(lines, number) for key, number in options.items()}
        | {NONE: nothing},
    }


def _question(worry: str, lines: list[str], options: dict[str, int]) -> dict:
    return _choice(
        "A note about this phone call, written for the parent's family, lists this worry: "
        f'"{worry}". In which one of these did the parent state it, in their own words or by '
        "agreeing to what they were asked?",
        "In none of these does the parent state this worry or agree to it.",
        lines,
        options,
    )


def _family_question(lines: list[str], options: dict[str, int]) -> dict:
    return _choice(
        "In which one of these did the parent say something their own family would want to hear "
        "from them: that someone in the family rang or came to see them, that they miss someone, "
        "or something they want their family to know?",
        "In none of these does the parent speak of family, of missing anyone, or of anything "
        "meant for them.",
        lines,
        options,
    )


def _asked_question(asked: str, lines: list[str], options: dict[str, int]) -> dict:
    return _choice(
        "The family asked for this question to be put to the parent on this call: "
        f'"{asked}". In which one of these did the parent answer it, in their own words or by '
        "agreeing to what they were asked?",
        "In none of these does the parent answer this question.",
        lines,
        options,
    )


def _put_question(asked: str, lines: list[str], options: dict[str, int]) -> dict:
    return {
        "type": "choice",
        "instructions": "The family asked for this question to be put to the parent on this call: "
        f'"{asked}". The companion may have worded it differently, or in another language. In which '
        "one of these did the companion put it to the parent?",
        "criteria": {
            key: f'The companion said: "{lines[number].removeprefix(COMPANION)}"'
            for key, number in options.items()
        }
        | {NONE: "In none of these does the companion put this question."},
    }


def _answer(probabilities: dict[str, float], options: dict[str, int]) -> Answer:
    shares = {key: p for key, p in probabilities.items() if key in options}
    best = max(shares, key=shares.__getitem__, default=None)
    # Said on one line or another: what is not "none". Something spoken of twice is shared
    # between two lines, so no one line's share says whether they said it.
    said = min(sum(shares.values()), 1 - probabilities.get(NONE, 0.0))
    return Answer(options.get(best), said, shares.get(best, 0.0))


class Asked(NamedTuple):
    """What the model says of one question of the family's."""

    answer: Answer  # the parent's line that answers it
    put: Answer  # the companion's line that put it


async def ask_about(
    transcript: str, asked: list[str], family_asked: list[str] = ()
) -> tuple[dict[str, Answer], Answer, list[Asked]]:
    """For each worry, for the family and for each question of theirs, the likeliest line and how
    sure the model was. One request."""
    lines = transcript.split("\n")
    options = parent_lines(transcript)
    said_by_us = _lines_of(transcript, COMPANION)
    wanted_of = {f"worry_{i}": _question(w, lines, options) for i, w in enumerate(asked)}
    wanted_of[FAMILY] = _family_question(lines, options)
    for index, text in enumerate(family_asked):
        wanted_of[f"question_{index}"] = _asked_question(text, lines, options)
        if said_by_us:
            wanted_of[f"put_{index}"] = _put_question(text, lines, said_by_us)
    async with httpx.AsyncClient() as client:
        answers = await decisions.ask(client, transcript, wanted_of, timeout=TIMEOUT_SECONDS)
    chosen = {
        worry: _answer(answers[f"worry_{index}"].probabilities, options)
        for index, worry in enumerate(asked)
    }
    theirs = [
        Asked(
            _answer(answers[f"question_{index}"].probabilities, options),
            _answer(answers[f"put_{index}"].probabilities, said_by_us)
            if said_by_us
            else Answer(None, 0.0, 0.0),
        )
        for index in range(len(family_asked))
    ]
    return chosen, _answer(answers[FAMILY].probabilities, options), theirs


def shown(answer: Answer) -> int | None:
    """The line to quote: none unless the model is sure that they said it."""
    return answer.line if answer.said >= SURE else None


async def find(
    transcript: str, note: dict[str, Any], asked: list[dict[str, Any]] = ()
) -> tuple[dict[str, Any], dict[str, questions.Looked]]:
    """What the note gains: one entry per worry, where a line of None means it was not found in
    the parent's words, and the line for the family where there is one. With it, for each
    question the call was given, the line that answers it and whether it was put at all."""
    chosen, family, theirs = await ask_about(transcript, worries(note), [q["text"] for q in asked])
    found: dict[str, Any] = {}
    lines = transcript.split("\n")

    def quote(answer: Answer) -> int | None:
        line = shown(answer)
        if line is None or not (note.get("summary") or "").endswith(UNVERIFIED):
            return line
        # Do not present an isolated yes to a dose question as a family message.
        before = next((s for s in reversed(lines[:line]) if s.startswith(COMPANION)), "")
        return None if medicine_text(lines[line]) or medicine_text(before) else line

    if chosen:
        notices = {EMERGENCY, FOLLOW_UP, PRECAUTION, URGENT}
        found["evidence"] = [
            {"concern": w, "line": None if w in notices else quote(a)} for w, a in chosen.items()
        ]
    if (line := quote(family)) is not None:
        found[FAMILY_LINE] = {"line": line}
    return found, {
        question["id"]: questions.Looked(shown(a.answer), shown(a.put) is not None)
        for question, a in zip(asked, theirs)
    }


async def _settle(asked: list, transcript: str, answers: dict | None, call_id: str) -> None:
    try:
        await questions.settle(asked, transcript, answers)
    except Exception as e:
        logger.warning(f"[Questions] Could not keep answers of call {call_id} ({type(e).__name__}).")


async def after_call(log: dict[str, Any]) -> None:
    """Add the parent's words to a saved call, and keep what came of the family's questions.
    Never raises: the call is already saved."""
    note = dict(log.get("extracted_data") or {})
    wanted_here = note.pop("evidence_pending", False)
    try:
        asked = await questions.to_settle(log["id"])
    except Exception as e:  # they stay waiting, and the next call asks them
        logger.warning(f"[Questions] Could not read those of call {log['id']} ({type(e).__name__}).")
        asked = []
    answers = None  # None: nobody looked, so nothing is said of whether they answered
    if wanted_here:
        try:
            found, answers = await find(log["transcript"], note, asked)
            note |= found
        except Exception as e:
            logger.warning(f"[Evidence] Call {log['id']} has none ({type(e).__name__}).")
    if asked:
        await _settle(asked, log["transcript"], answers, log["id"])
    if not wanted_here:
        return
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
