"""One comparing test: every sentence a review found wrong, and every sentence Sarvam 105B really
wrote, keeps its verdict. A change of the check that moves one has to be written down here."""

import json
from pathlib import Path

import pytest
from test_spoken_guard import RECORDED, sentences

from app.voice.spoken_guard import Turn

REVIEWED = json.loads((Path(__file__).parents[1] / "fixtures" / "reviewed_sentences.json").read_text("utf-8"))


@pytest.mark.parametrize("row", REVIEWED["sentences"], ids=lambda row: f"{row['review']}-{row['lang']}-{row['reply']}")
def test_a_reviewed_sentence_keeps_its_verdict(row):
    turn = Turn(row["lang"], row["heard"], medicines=row.get("medicines", ()))
    assert (turn.take(row["reply"]) == row["reply"]) is row["said"]


async def test_every_recorded_sentence_that_is_no_slip_is_said():
    """By sentence, not by reply: one harmless line is not lost because its reply also held another."""
    stopped = []
    for reply in RECORDED:
        turn = Turn(reply["lang"], reply.get("heard"))
        flagged = {*reply.get("slip", []), *reply.get("noting", [])}
        for part in await sentences(reply["text"]):
            said = turn.take(part)
            if part not in flagged and said != part:
                stopped.append((reply["id"], part))
    assert stopped == []
