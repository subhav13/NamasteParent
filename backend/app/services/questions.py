"""Questions of the family's own for the next call: what may be asked, and what came of it.

A question may not mention a medicine, a dose or a treatment at all. Asha already asks about
each confirmed medicine by name and time, so nothing is lost, and no question can carry advice
about one into a call. Nor may it tell them to take, skip or stop something, or ask for a code or
an account detail. Words are matched by how they sound, whichever script they are typed in
(`sounds.py`). The lists are written by us and are not complete. The gate reads the raw transcript
of a voice note as well as the text the family confirmed, when it is heard and when it is saved. The
transcript is not kept: when a call starts, the confirmed text is checked again, against the
medicines confirmed by then.

A call is given at most two, the oldest first. The Decisions model (`evidence.py`) is asked of
each which line of Asha's put it and which line of the parent's answers it, and an answer is that
line, never a summary. A call that never got to a question does not count as asking it: after two
that asked and heard nothing, or three that never got to it, it comes back to the family to ask
themselves. Where nobody could look, two calls are allowed, and the family is told to read them.
"""

import re
import unicodedata
from collections.abc import Iterable
from typing import Any, NamedTuple

from fastapi import HTTPException

from app import database
from app.logger import logger
from app.services import dictation, sounds, translation
from app.services.doses import confirmed_name, naming_words
from app.services.question_words import (
    AMOUNT,
    BEFORE_A_WORD,
    CODES,
    INSTRUCTIONS,
    LATIN,
    SCRIPTS,
    WHOLE_STARTS,
)

MAX_CHARS = 200
MAX_WAITING = 4
ASKED_PER_CALL = 2
GIVEN_BACK_AFTER = 2  # calls that had it and heard no answer
UNREACHED_GIVEN_BACK = 3  # calls that had it and never got to it
COMPANION = "Assistant: "
PARENT = "User: "

FULL = f"{MAX_WAITING} questions are already waiting for Asha. Remove one first."
NOTES_USED_UP = (
    "You have used today's allowance for voice notes. Type your question instead; "
    "it starts again at midnight UTC."
)

# Why a text is refused: what it says, not only that it is.
MEDICINE, CODE = "medicine", "code"
_WORDS = re.compile(
    "|".join(
        [
            rf"(?<![a-z])(?:{LATIN})(?![a-z])",
            AMOUNT,
            rf"{BEFORE_A_WORD}(?:{'|'.join(SCRIPTS[language] for language in WHOLE_STARTS)})",
            *(words for language, words in SCRIPTS.items() if language not in WHOLE_STARTS),
        ]
    ),
    re.IGNORECASE,
)
_INSTRUCTS = re.compile("|".join(INSTRUCTIONS), re.IGNORECASE)
_CODES = re.compile("|".join(CODES), re.IGNORECASE)
_AROUND_A_WORD = ".,!?;:।\"'“”‘’()-"
_NOT_A_NAME = re.compile(r"\d+(?:\.\d+)?|\b(?:mg|mcg|ml|iu|tab|tablet|capsule|syrup)\b")


def reason(gender: str | None, kind: str = MEDICINE) -> str:
    """Why a question is refused, and the way forward."""
    them = {"female": "her", "male": "him"}.get(gender or "", "them")
    if kind == CODE:
        return f"Asha never asks for codes or account details. Ring {them}."
    return f"Asha never passes on advice about medicines. Ring {them}, or ask the doctor."


def _plain(text: str) -> str:
    """One spelling for each letter, however the text was typed."""
    text = unicodedata.normalize("NFC", text).replace("\u200c", "").replace("\u200d", "")
    return text.replace("\u2019", "'").casefold()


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
    """A medicine, a dose or a treatment, in any of the ten languages or English: by a word for
    one, by its sound, by a confirmed name, or by an instruction about it that names none."""
    plain = _plain(text)
    return bool(
        _WORDS.search(plain)
        or _INSTRUCTS.search(plain)
        or sounds.medicine_words(plain)
        or _names(plain, medicines)
        or sounds.named(plain, medicines)
    )


def why_refused(text: str, medicines: list[str]) -> str | None:
    """What keeps a text out of a call, if anything does."""
    if _CODES.search(_plain(text)):
        return CODE
    return MEDICINE if mentions_medicine(text, medicines) else None


def refused(texts: Iterable[str | None], medicines: list[str]) -> str | None:
    """What keeps any of these out. A code outranks a medicine: it is the worse of the two."""
    found = {why_refused(text, medicines) for text in texts if text}
    return CODE if CODE in found else MEDICINE if MEDICINE in found else None


async def medicines_of(parent_id: str) -> list[str]:
    """The confirmed medicines: the only ones known by name."""
    reminders = await database.get_confirmed_reminders(parent_id)
    return list(dict.fromkeys(r["title"] for r in reminders if r["kind"] == "medicine"))


def _asked_next(waiting: list[dict], medicines: list[str]) -> list[dict]:
    """Of the waiting ones, newest first, those the next call takes."""
    passing = [q for q in reversed(waiting) if not why_refused(q["text"], medicines)]
    return passing[:ASKED_PER_CALL]


async def listing(parent: dict) -> list[dict[str, Any]]:
    """The parent's questions, newest first. A waiting one is marked as on the list for the next
    call, or, if a medicine confirmed since now stands in it, with why it will not be asked."""
    medicines = await medicines_of(parent["id"])
    rows = await database.family_questions(parent["id"])
    waiting = [q for q in rows if q["status"] == "waiting"]
    chosen = {q["id"] for q in _asked_next(waiting, medicines)}
    held = {q["id"]: kind for q in waiting if (kind := why_refused(q["text"], medicines))}
    gender = parent.get("gender")
    return [
        q | {"next": q["id"] in chosen, "refused": reason(gender, held[q["id"]]) if q["id"] in held else None}
        for q in rows
    ]


async def add(parent: dict, text: str, language: str, heard: str | None) -> dict[str, Any]:
    """Keep the one text the family confirmed, if it passes the gate and there is room."""
    if kind := refused([text, heard], await medicines_of(parent["id"])):
        raise HTTPException(status_code=422, detail=reason(parent.get("gender"), kind))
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
        "refused": reason(parent.get("gender"), held) if held else None,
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


class Looked(NamedTuple):
    """What was found of one question in a call's transcript."""

    answer: int | None  # the parent's line that answers it
    put: bool  # whether a line of Asha's put it to them


def outcome(question: dict, lines: list[str], looked: Looked | None) -> dict[str, Any]:
    """What a question becomes after a call that had it. `looked` is None where nobody did."""
    changes: dict[str, Any] = {"counted_call_id": question["call_id"]}
    if looked and looked.answer is not None:
        before = (said for said in reversed(lines[: looked.answer]) if said.startswith(COMPANION))
        return changes | {
            "status": "answered",
            "answer": lines[looked.answer].removeprefix(PARENT),
            "answer_to": next(before, "").removeprefix(COMPANION) or None,
        }
    counts = {key: question.get(key, 0) for key in ("unanswered", "unchecked", "unreached")}
    if looked is None:
        counts["unchecked"] += 1
    elif looked.put:
        counts["unanswered"] += 1
    else:
        counts["unreached"] += 1
    if counts["unanswered"] + counts["unchecked"] >= GIVEN_BACK_AFTER:
        # A call nobody checked may have held an answer: nothing is said of one.
        status = "had" if counts["unchecked"] else "returned"
    else:
        status = "returned" if counts["unreached"] >= UNREACHED_GIVEN_BACK else "waiting"
    return changes | counts | {"status": status}


async def settle(
    asked: list[dict[str, Any]], transcript: str, found: dict[str, Looked] | None
) -> None:
    """Keep what came of the questions a call had. `found` is None where nobody looked."""
    lines = transcript.split("\n")
    for question in asked:
        looked = None if found is None else found.get(question["id"])
        changes = outcome(question, lines, looked)
        await database.with_retries(
            lambda: database.update_family_question(question["id"], changes)
        )
