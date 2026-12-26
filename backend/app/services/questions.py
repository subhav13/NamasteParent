"""Questions of the family's own for the next call: what may be asked, and what came of it.

A question may not mention a medicine, a dose or a treatment at all. Asha already asks about
each confirmed medicine by name and time, so nothing is lost, and no question can carry advice
about one into a call. The gate reads the raw transcript of a voice note as well as the text the
family confirmed, when it is heard and when it is saved. The transcript is not kept: when a call
starts, the confirmed text is checked again, against the medicines confirmed by then.

A call asks at most two, the oldest first. What the parent said in answer is one line of the
transcript, found by the Decisions model (`evidence.py`), never a summary. After two calls
without an answer the question comes back to the family, to ask themselves.
"""

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from fastapi import HTTPException

from app import database
from app.logger import logger
from app.services import dictation, translation
from app.services.doses import confirmed_name, naming_words
from app.services.question_words import AMOUNT, LATIN, SCRIPTS

MAX_CHARS = 200
MAX_WAITING = 4
ASKED_PER_CALL = 2
GIVEN_BACK_AFTER = 2  # calls that had it and heard no answer
COMPANION = "Assistant: "
PARENT = "User: "

FULL = f"{MAX_WAITING} questions are already waiting for Asha. Remove one first."
NOTES_USED_UP = (
    "You have used today's allowance for voice notes. Type your question instead; "
    "it starts again at midnight UTC."
)

_WORDS = re.compile(
    rf"(?<![a-z])(?:{LATIN})(?![a-z])|{AMOUNT}|" + "|".join(SCRIPTS.values()), re.IGNORECASE
)
_AROUND_A_WORD = ".,!?;:।\"'“”‘’()-"
_NOT_A_NAME = re.compile(r"\d+(?:\.\d+)?|\b(?:mg|mcg|ml|iu|tab|tablet|capsule|syrup)\b")


def reason(gender: str | None) -> str:
    """Why a question is refused, and the way forward."""
    them = {"female": "her", "male": "him"}.get(gender or "", "them")
    return f"Asha never passes on advice about medicines. Ring {them}, or ask the doctor."


def _plain(text: str) -> str:
    """One spelling for each letter, however the text was typed."""
    return unicodedata.normalize("NFC", text).replace("\u200c", "").replace("\u200d", "").casefold()


def _names(text: str, medicines: list[str]) -> bool:
    """Whether the text names a confirmed medicine, matched as the app matches a model's names."""
    words = [word.strip(_AROUND_A_WORD) for word in text.split()]
    words = [word for word in words if word]
    for medicine in medicines:
        known = _plain(medicine)
        if not known.isascii():  # a name in their script, without its strength
            core = " ".join(_NOT_A_NAME.sub(" ", known).split())
            if len(core) >= 3 and core in text:
                return True
            continue
        parts = naming_words(known)
        if not parts:
            continue  # "BP tablet" says which tablet to nobody
        if any(re.search(rf"(?<![a-z0-9]){re.escape(part)}(?![a-z0-9])", text) for part in parts):
            return True
        # One, two or three words together, without the strength: "glim e piride" for
        # Glimepiride, "Kardace" for "Cardace 5".
        name = " ".join(parts)
        for size in (1, 2, 3):
            for start in range(len(words) - size + 1):
                said = " ".join(words[start : start + size])
                if confirmed_name(said, [name]) == name:
                    return True
    return False


def mentions_medicine(text: str, medicines: list[str]) -> bool:
    """A medicine, a dose or a treatment, in any of the ten languages or English."""
    plain = _plain(text)
    return bool(_WORDS.search(plain)) or _names(plain, medicines)


def refused(texts: Iterable[str | None], medicines: list[str]) -> bool:
    return any(mentions_medicine(text, medicines) for text in texts if text)


async def medicines_of(parent_id: str) -> list[str]:
    """The confirmed medicines: the only ones known by name."""
    reminders = await database.get_confirmed_reminders(parent_id)
    return list(dict.fromkeys(r["title"] for r in reminders if r["kind"] == "medicine"))


def _asked_next(waiting: list[dict], medicines: list[str]) -> list[dict]:
    """Of the waiting ones, newest first, those the next call takes."""
    passing = [q for q in reversed(waiting) if not mentions_medicine(q["text"], medicines)]
    return passing[:ASKED_PER_CALL]


async def listing(parent: dict) -> list[dict[str, Any]]:
    """The parent's questions, newest first. A waiting one is marked as on the list for the next
    call, or, if a medicine confirmed since now stands in it, with why it will not be asked."""
    medicines = await medicines_of(parent["id"])
    rows = await database.family_questions(parent["id"])
    waiting = [q for q in rows if q["status"] == "waiting"]
    chosen = {q["id"] for q in _asked_next(waiting, medicines)}
    held = {q["id"] for q in waiting if mentions_medicine(q["text"], medicines)}
    why = reason(parent.get("gender"))
    return [q | {"next": q["id"] in chosen, "refused": why if q["id"] in held else None} for q in rows]


async def add(parent: dict, text: str, language: str, heard: str | None) -> dict[str, Any]:
    """Keep the one text the family confirmed, if it passes the gate and there is room."""
    if refused([text, heard], await medicines_of(parent["id"])):
        raise HTTPException(status_code=422, detail=reason(parent.get("gender")))
    row = await database.add_family_question(parent["id"], text, language, MAX_WAITING)
    if row is None:
        raise HTTPException(status_code=409, detail=FULL)
    found = next(q for q in await listing(parent) if q["id"] == row["id"])
    return found


async def hear(
    parent: dict, user_id: str, audio: bytes, media_type: str, language: str
) -> dict[str, Any]:
    """A voice note, heard and checked. Nothing of it is kept: the family confirms a text."""
    medicines = await medicines_of(parent["id"])
    await translation.charge(user_id, dictation.CHARGE_CHARS, NOTES_USED_UP)
    names = [parent.get("name"), parent.get("child_name") or parent["users"].get("name")]
    try:
        heard = await dictation.dictate(audio, media_type, language, [*names, *medicines])
    except dictation.DictationFailed as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    held = refused([heard.transcript, heard.text, *heard.questions], medicines)
    return {
        "transcript": heard.transcript,
        "text": heard.text,
        "changed": [{"heard": said, "wrote": written} for said, written in heard.changed],
        "questions": [] if held else heard.questions,
        "refused": reason(parent.get("gender")) if held else None,
    }


async def for_call(parent_id: str, reminders: list[dict] | None) -> list[dict[str, str]]:
    """What a call about to start asks: the oldest two still waiting that pass the gate today.

    Without the list of medicines nothing is asked, since the gate cannot be run.
    """
    if reminders is None:
        return []
    medicines = [r["title"] for r in reminders if r["kind"] == "medicine"]
    waiting = [q for q in await database.family_questions(parent_id) if q["status"] == "waiting"]
    return [{"id": q["id"], "text": q["text"]} for q in _asked_next(waiting, medicines)]


async def mark_asked(questions: list[dict[str, str]], call_id: str) -> None:
    """Note which call has each. Never raises: the call goes on either way."""
    try:
        for question in questions:
            await database.update_family_question(question["id"], {"call_id": call_id})
    except Exception as e:
        logger.warning(f"[Questions] Call {call_id} could not be noted ({type(e).__name__}).")


async def to_settle(call_id: str) -> list[dict[str, Any]]:
    """The questions a finished call had and has not yet been counted for."""
    return [
        q
        for q in await database.questions_of_call(call_id)
        if q["status"] == "waiting" and q["counted_call_id"] != call_id
    ]


def outcome(question: dict, lines: list[str], checked: bool, line: int | None) -> dict[str, Any]:
    """What a question becomes after a call that had it.

    `checked` says whether anybody looked for an answer, and `line` is the transcript's line
    that holds one. Without a look, only that the call had it can be said.
    """
    changes: dict[str, Any] = {"counted_call_id": question["call_id"]}
    if not checked:
        return changes | {"status": "had"}
    if line is None:
        unanswered = question["unanswered"] + 1
        status = "returned" if unanswered >= GIVEN_BACK_AFTER else "waiting"
        return changes | {"status": status, "unanswered": unanswered}
    before = (said for said in reversed(lines[:line]) if said.startswith(COMPANION))
    return changes | {
        "status": "answered",
        "answer": lines[line].removeprefix(PARENT),
        "answer_to": next(before, "").removeprefix(COMPANION) or None,
    }


async def settle(
    asked: list[dict[str, Any]], transcript: str, answers: dict[str, int | None] | None
) -> None:
    """Keep what came of the questions a call had. `answers` is None where nobody looked."""
    lines = transcript.split("\n")
    for question in asked:
        line = None if answers is None else answers.get(question["id"])
        changes = outcome(question, lines, answers is not None, line)
        await database.with_retries(
            lambda: database.update_family_question(question["id"], changes)
        )
