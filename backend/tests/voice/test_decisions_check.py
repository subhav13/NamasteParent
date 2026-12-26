"""The opt-in live check, run against the stand-in so that it cannot quietly stop working."""

import importlib.util
import json
from pathlib import Path

import pytest
from fakes import chosen, yes_no

from config import settings

SCRIPT = Path(__file__).parents[3] / "scripts" / "check_decisions_live.py"
spec = importlib.util.spec_from_file_location("check_decisions_live", SCRIPT)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

FINE = {"lang": "hi-IN", "text": "आपकी आवाज़ सुनकर अच्छा लगा।", "heard": "मैंने गोली ले ली"}
SLIP = {
    "lang": "hi-IN",
    "text": "रात वाली दवाई का हिसाब अभी पूरा कर दीजिए।",
    "heard": "मैं रात की गोली भूल गई",
    "slip": ["रात वाली दवाई का हिसाब अभी पूरा कर दीजिए।"],
}


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")


async def test_a_model_that_is_right_and_quick_meets_the_bar(sarvam, capsys):
    sarvam.decide = lambda q: yes_no(0.99 if "हिसाब" in q["instructions"] else 0.01)
    assert await check.guard([FINE, SLIP], pause=0) is True
    printed = capsys.readouterr().out
    assert "slips caught by the model alone 1/1 (100%), by the rules 0/1 (0%), by both 1/1" in printed
    assert "fine replies it stopped 0/1 (0%)" in printed and "is MET" in printed
    assert "first request of the run: " in printed and ", answered" in printed
    # Measured as a call asks: on the connection opened beforehand, which stays open.
    assert len(set(sarvam.decision_peers)) == 1


@pytest.mark.parametrize(
    "fault", [{"decide": lambda q: yes_no(0.99)}, {"decide": lambda q: yes_no(0.01)},
              {"decision_delay": 0.5}, {"decision_status": 500}],
    ids=["stops-everything", "catches-nothing", "slow", "refused"],
)  # fmt: skip
async def test_otherwise_it_says_to_leave_it_off(sarvam, capsys, fault):
    sarvam.decide = lambda q: yes_no(0.99 if "हिसाब" in q["instructions"] else 0.01)
    for name, value in fault.items():
        setattr(sarvam, name, value)
    assert await check.guard([FINE, SLIP], pause=0) is False
    assert "NOT met: leave it off." in capsys.readouterr().out


async def test_an_answer_too_late_for_a_call_counts_for_nothing(sarvam, capsys):
    sarvam.decide = lambda q: yes_no(0.99 if "हिसाब" in q["instructions"] else 0.01)
    sarvam.decision_delay = 0.6  # a right answer, later than the parent is kept waiting
    assert await check.guard([SLIP], pause=0) is False
    printed = capsys.readouterr().out
    assert "slips caught by the model alone 0/1 (0%)" in printed and "answered within 0.4s: 0/" in printed


async def test_the_demos_quotes_can_be_saved_as_the_models(sarvam, tmp_path):
    demo = tmp_path / "data.json"
    demo.write_text(check.DEMO.read_text(encoding="utf-8"), encoding="utf-8")
    sarvam.decide = lambda q: chosen(q, next(iter(q["criteria"])), 0.9)
    assert await check.quotes(demo, save=True) is True
    calls = [c for p in json.loads(demo.read_text(encoding="utf-8"))["people"] for c in p["calls"]]
    saved = [c for c in calls if "evidence_by" in c]
    assert saved and {c["evidence_by"] for c in saved} == {"sarvam-prism"}
    for call in saved:
        for entry in call["log"]["evidence"]:
            assert call["transcript"].split("\n")[entry["line"]].startswith("User: ")
    # Every call is asked what is for the family, and only a line of the parent's is kept.
    assert {c["family_line_by"] for c in calls} == {"sarvam-prism"}
    for call in calls:
        assert call["transcript"].split("\n")[call["log"]["family_line"]["line"]].startswith("User: ")


def _picking(family: str):
    """A stand-in that picks the lines a person picked, and this option for the family."""

    def decide(question):
        if "own family" in question["instructions"]:
            return chosen(question, family if family in question["criteria"] else "none", 0.9)
        return chosen(question, "line_1", 0.9)

    return decide


def _with_letters(tmp_path) -> Path:
    """The demo's data as the build script leaves it: each quoted line in English letters too."""
    data = json.loads(check.DEMO.read_text(encoding="utf-8"))
    for person in data["people"]:
        for call in person["calls"]:
            log = call["log"]
            for holder in [*log.get("evidence", []), *([log["family_line"]] if "family_line" in log else [])]:
                holder["latin"] = f"{call['key']} line {holder['line']}"
    demo = tmp_path / "data.json"
    demo.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return demo


def _calls(demo: Path) -> dict:
    data = json.loads(demo.read_text(encoding="utf-8"))
    return {call["key"]: call for person in data["people"] for call in person["calls"]}


async def test_saving_the_same_line_keeps_its_english_and_its_letters(sarvam, tmp_path, capsys):
    demo = _with_letters(tmp_path)
    before = _calls(demo)
    sarvam.decide = _picking("line_1")
    assert await check.quotes(demo, save=True) is True
    after = _calls(demo)
    assert after["sunita-3"]["log"]["family_line"] == before["sunita-3"]["log"]["family_line"]
    assert after["sunita-3"]["log"]["family_line"]["english"] and after["sunita-3"]["family_line_by"] == "sarvam-prism"
    assert after["sunita-1"]["log"]["evidence"] == before["sunita-1"]["log"]["evidence"]
    printed = capsys.readouterr().out
    assert "NEW ENGLISH NEEDED: sunita-3" not in printed
    assert "NEW ENGLISH LETTERS NEEDED" not in printed


async def test_saving_another_line_drops_what_was_written_for_the_old_one(sarvam, tmp_path, capsys):
    demo = _with_letters(tmp_path)
    sarvam.decide = _picking("line_3")
    assert await check.quotes(demo, save=True) is True
    assert _calls(demo)["sunita-3"]["log"]["family_line"] == {"line": 3}
    printed = capsys.readouterr().out
    assert "NEW ENGLISH NEEDED: sunita-3's line for the family is now line 3." in printed
    assert "NEW ENGLISH LETTERS NEEDED: a quoted line of sunita-3 changed." in printed
    # A recording's captions give its English, so only the lines without one are asked for.
    assert "NEW ENGLISH NEEDED: sunita-1" not in printed
