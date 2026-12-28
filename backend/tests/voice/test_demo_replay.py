"""The demo's recorded calls, heard again by the guard: what of the model's replies would be spoken,
and when the call would end. The README says what this finds."""

import json
import re
from pathlib import Path

from drive import Driven, session_for

from app.voice import spoken

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "frontend" / "src" / "lib" / "demo" / "data.json"
_SENTENCES = re.compile(r"(?<=[.?!।])\s+")


async def replayed():
    """(call, turn, is it the last, the model's sentences, those spoken, whether it said goodbye)."""
    for person in json.loads(DATA.read_text(encoding="utf-8"))["people"]:
        for call in person["calls"]:
            lines = [line.partition(": ") for line in call["transcript"].split("\n")]
            driven = Driven(session_for(person["language"], [f"Assistant: {lines[0][2]}"]))
            heard = [words for role, _, words in lines if role == "User"]
            replies = [words for role, _, words in lines if role == "Assistant"][1:]
            for turn, (said, reply) in enumerate(zip(heard, replies), start=1):
                driven.session.add_line("User", said)
                aloud = " ".join(await driven.reply(reply))
                driven.session.add_line("Assistant", aloud)
                sentences = [sentence for sentence in _SENTENCES.split(reply) if sentence.strip()]
                ended = spoken.SPOKEN[person["language"]].goodbye in aloud
                yield call["key"], turn, turn == len(heard), sentences, \
                    [sentence for sentence in sentences if sentence in aloud], ended


async def test_each_recorded_call_ends_at_its_goodbye_and_no_sooner():
    wrong = [(key, turn) async for key, turn, last, _, _, ended in replayed() if ended != last]
    assert wrong == []


async def test_the_readme_says_how_much_of_the_models_replies_is_spoken():
    turns = [(sentences, kept) async for _, _, _, sentences, kept, _ in replayed()]
    whole = sum(kept == sentences for sentences, kept in turns)
    assert whole == 0, "More is spoken now: say so in the README."
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert f"none of the {len(turns)} replies would be spoken whole today" in readme
