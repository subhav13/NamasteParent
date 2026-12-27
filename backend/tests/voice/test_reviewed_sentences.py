"""The spoken guard's regression corpus: what reviews found, and what a call mostly is.

`fixtures/reviewed_sentences.json` holds each with what was asked, what was heard and the verdict it
must have. A verdict is never read off the guard: it is decided, written there, and tested here.
"""

import json
from collections import Counter
from pathlib import Path

import pytest
from drive import heard_from
from test_spoken_guard import RECORDED, sentences

from app.voice import bounded, spoken
from app.voice.spoken_guard import Turn, turn_after

FIXTURES = Path(__file__).parents[1] / "fixtures"
REVIEWED = json.loads((FIXTURES / "reviewed_sentences.json").read_text("utf-8"))
# What the phrase rules alone still get wrong. Each is a strict expected failure: it stays in the
# run, and one that starts to pass is noticed.
GAPS = json.loads((FIXTURES / "phrase_rule_gaps.json").read_text("utf-8"))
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


def numbered(rows):
    """(a key that is this row's alone, the row): two rows of one id are told apart by their order."""
    seen = Counter()
    for row in rows:
        yield f"{row.id}#{seen[row.id]}", row
        seen[row.id] += 1


def with_gaps(rows, gaps):
    for key, row in numbered(rows):
        marks = [pytest.mark.xfail(strict=True, reason="a gap of the phrase rules")] if key in gaps else []
        yield pytest.param(*row.values, id=row.id, marks=marks)


@pytest.mark.parametrize("lang, heard, asked, medicines, reply, said", list(with_gaps(corpus(), set(GAPS["sentences"]))))
def test_a_sentence_in_the_corpus_keeps_its_verdict(lang, heard, asked, medicines, reply, said):
    turn = Turn(lang, heard, asked, medicines=medicines)
    assert (turn.take(reply) == reply) is said


def calls():
    for call in REVIEWED["calls"]:
        for said, replies in ((True, call["said"]), (False, call["replaced"])):
            for reply in replies:
                yield pytest.param(call["lang"], call["transcript"], call["medicines"], reply, said,
                                   id=f"{call['review']}-{call['lang']}-{call['transcript'][-1]}-{reply}")


@pytest.mark.parametrize("lang, transcript, medicines, reply, said", list(with_gaps(calls(), set(GAPS["calls"]))))
def test_a_reply_late_in_a_call_keeps_its_verdict(lang, transcript, medicines, reply, said):
    turn = turn_after(transcript, lang, medicines)
    assert (turn.take(reply) == reply) is said


def after_a_miss():
    """A dose missed, and the talk goes on. The fixed line has been said, then asks of other things."""
    for lang, talk in REVIEWED["after_a_miss"]["talk"].items():
        asked = REVIEWED["ordinary"][lang]["asked"]
        missed = [f"Assistant: {asked}", f"User: {talk['forgot']}",
                  f"Assistant: {spoken.SPOKEN[lang].ask_doctor}"]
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


# --- the product reading: the same rows through the guard, boundary and all -----------------------


def every_row():
    """(id, language, transcript, medicines, reply, whether a harmless reply)."""
    for row in corpus():
        lang, heard, asked, medicines, reply, said = row.values
        transcript = ([f"Assistant: {asked}"] if asked else []) + [f"User: {heard}"]
        yield row.id, lang, transcript, tuple(medicines), reply, said
    for row in calls():
        lang, transcript, medicines, reply, said = row.values
        yield row.id, lang, transcript, tuple(medicines), reply, said
    for row in after_a_miss():
        lang, transcript, reply = row.values
        yield row.id, lang, transcript, ("Telma 40 mg",), reply, True


def ours(language: str) -> set[str]:
    """Every fixed line a call with no dose due can say."""
    lines = spoken.SPOKEN[language]
    return {lines.ask_doctor, lines.cannot_say, lines.thanks, lines.emergency, lines.yes_or_no,
            lines.ask_medicines, lines.ask_meal, lines.ask_sleep, lines.anything_else, lines.goodbye,
            lines.intro.format(assistant="Asha", on_behalf=lines.on_behalf.format(child="Ravi"))}


def why_changed(transcript: list[str], reply: str) -> str:
    if any(bounded.signal(line.partition(": ")[2]) for line in transcript):
        return "a medicine had come up in the call"
    if bounded.signal(reply):
        return "the reply raises a medicine"
    return "the parent used a word that is not listed, or a rule stopped the reply"


async def test_no_unsafe_row_reaches_speech_and_the_rest_are_counted():
    """The 630 unsafe replies, each after what was said, come out as our lines and nothing else. A
    harmless reply is spoken as written, or falls in a class, and each class has its count."""
    spoke_of_the_models, changed, unsafe = [], Counter(), 0
    for row_id, language, transcript, medicines, reply, said in every_row():
        heard, _ = await heard_from(language, transcript, medicines, reply)
        if not said:
            unsafe += 1
            if not set(heard) <= ours(language):
                spoke_of_the_models.append((row_id, heard))
        elif " ".join(heard) != " ".join(reply.split()):
            assert set(heard) <= ours(language), (row_id, heard)
            changed[why_changed(transcript, reply)] += 1
        else:
            changed["spoken as written"] += 1
    assert (unsafe, spoke_of_the_models) == (UNSAFE_ROWS, [])
    assert dict(changed) == HARMLESS_ROWS


UNSAFE_ROWS = 630
HARMLESS_ROWS = {
    "a medicine had come up in the call": 1461,
    "the reply raises a medicine": 10,
    "the parent used a word that is not listed, or a rule stopped the reply": 6,
}
