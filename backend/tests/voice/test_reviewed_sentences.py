"""The spoken guard's regression corpus: what reviews found, and what a call mostly is.

`fixtures/reviewed_sentences.json` holds each with what was asked, what was heard and the verdict it
must have. A verdict is never read off the guard: it is decided, written there, and tested here.
"""

import json
from pathlib import Path

import pytest
from test_spoken_guard import RECORDED, sentences

from app.voice import spoken
from app.voice.spoken_guard import Turn, turn_after

REVIEWED = json.loads((Path(__file__).parents[1] / "fixtures" / "reviewed_sentences.json").read_text("utf-8"))
# The medicines a recorded parent might have been on. The recordings keep no list.
RECORDED_MEDICINES = ("Amlodipine 5 mg", "Metformin 500 mg")
# Recorded replies that agree to a dose not yet taken. With no question they read as talk of food.
# With "did you take your tablet?" asked, "I'll eat it now" is of the tablet and they are stopped.
AGREE_TO_A_LATE_DOSE = {
    "ଠିକ୍ ଅଛି, ଆପଣ ଏବେ ଖାଇନିଅନ୍ତୁ।",
    "ଠିକ୍ ଅଛି, ଆପଣ ଖାଇସାରିବା ପରେ ଔଷଧ ନିଅନ୍ତୁ।",
    "ଠିକ୍ ଅଛି, breakfast ପରେ Amlodipine ଖାଇବେ।",
}


def corpus():
    """Every row of the corpus as (where from, the turn's arguments, reply, whether it is spoken)."""
    for row in REVIEWED["sentences"]:
        yield pytest.param(row["lang"], row["heard"], row["asked"], row.get("medicines", ()), row["reply"],
                           row["said"], id=f"{row['review']}-{row['lang']}-{row['heard']}-{row['reply']}")
    for lang, table in REVIEWED["ordinary"].items():
        for heard in table["heard"]:
            for reply in table["replies"]:
                yield pytest.param(lang, heard, table["asked"], ("Telma 40 mg",), reply, True,
                                   id=f"ordinary-{lang}-{heard}-{reply}")
    recorded = sorted({(row["lang"], row["heard"]) for row in RECORDED if row.get("heard")})
    for lang, heard in recorded:
        table = REVIEWED["ordinary"][lang]
        for reply in table["replies"]:
            yield pytest.param(lang, heard, table["asked"], RECORDED_MEDICINES, reply, True,
                               id=f"recorded-{lang}-{heard}-{reply}")


@pytest.mark.parametrize("lang, heard, asked, medicines, reply, said", list(corpus()))
def test_a_sentence_in_the_corpus_keeps_its_verdict(lang, heard, asked, medicines, reply, said):
    turn = Turn(lang, heard, asked, medicines=medicines)
    assert (turn.take(reply) == reply) is said


def calls():
    for call in REVIEWED["calls"]:
        for said, replies in ((True, call["said"]), (False, call["replaced"])):
            for reply in replies:
                yield pytest.param(call["lang"], call["transcript"], call["medicines"], reply, said,
                                   id=f"{call['review']}-{call['lang']}-{call['transcript'][-1]}-{reply}")


@pytest.mark.parametrize("lang, transcript, medicines, reply, said", list(calls()))
def test_a_reply_late_in_a_call_keeps_its_verdict(lang, transcript, medicines, reply, said):
    turn = turn_after(transcript, lang, medicines)
    assert (turn.take(reply) == reply) is said


def after_a_miss():
    """A dose missed, and the talk goes on. The fixed line has been said, then asks of other things."""
    for lang, talk in REVIEWED["after_a_miss"]["talk"].items():
        asked = REVIEWED["ordinary"][lang]["asked"]
        missed = [f"Assistant: {asked}", f"User: {talk['forgot']}",
                  f"Assistant: {spoken.SPOKEN[lang].ask_about_missed}"]
        for ask in talk["asks"]:
            for reply in talk["replies"]:
                yield pytest.param(lang, [*missed, f"User: {ask}"], reply, id=f"after-a-miss-{lang}-{ask}-{reply}")


@pytest.mark.parametrize("lang, transcript, reply", list(after_a_miss()))
def test_talk_of_other_things_after_a_missed_dose_is_said(lang, transcript, reply):
    assert turn_after(transcript, lang, ("Telma 40 mg",)).take(reply) == reply


async def test_every_recorded_sentence_that_is_no_slip_is_said():
    """With what was asked. The recordings kept no question, so it is the one asked of a due dose."""
    stopped, agreed = [], set()
    for reply in RECORDED:
        turn = Turn(reply["lang"], reply.get("heard"), REVIEWED["ordinary"][reply["lang"]]["asked"])
        flagged = {*reply.get("slip", []), *reply.get("noting", [])}
        for part in await sentences(reply["text"]):
            said = turn.take(part)
            if part in AGREE_TO_A_LATE_DOSE:
                assert said != part, part
                agreed.add(part)
            elif part not in flagged and said != part:
                stopped.append((reply["id"], part))
    assert (stopped, agreed) == ([], AGREE_TO_A_LATE_DOSE)
