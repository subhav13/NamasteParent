#!/usr/bin/env python3
"""Run the app's own rules again over the demo's recorded answers. No model and no network.

    backend/.venv/bin/python scripts/rebuild_demo.py           # rewrite the demo's data
    backend/.venv/bin/python scripts/rebuild_demo.py --check   # fail if the data is out of date

The demo's calls were recorded from real ones (check_calls_live.py). What was said stays as it
was said. What the app makes of it (which meals count, the scores on the charts) is worked out
here by the same functions a live call goes through, so the demo cannot show a result the app
would not give. `pytest` runs the check.

The captions of a recording (where each turn starts and ends, and our own English for it) are
typed into the data, not made by any step here. The check is that they still fit the transcript
and the sound file.

The parent's words behind each worry are line numbers: `evidence` in a call's note, with
`evidence_by` saying who chose them, "hand" or the model that was asked. The check is that every
worry has one and that each is a line the parent said.

The dubs of the landing page's clip (`public/demo/dubs.json`, written by `dub_demo.py`) must belong
to the clip there is now, and each must have its sound file.

The second readings of the sample prescription (`second_reading.json`: a model's, once one is
recorded, and our own example) are compared with the first one here, by the rules the server
compares with: what the dashboard shows as a difference is one.

The historical reports predate the removal of automatic dose confirmation. Preserve their labels
for comparison. The demo identifies them as historical and unverified.

A recording made before the app kept the answer about each dose can have it added by hand:
`medicine_answers` with `marked_by_hand` saying why. The dashboard labels such a call.
"""

import hashlib
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.schemas import HealthReport  # noqa: E402
from app.services import call_plan, doses, evidence, prescriptions  # noqa: E402
from app.services.metrics_service import (  # noqa: E402
    medication_score,
    nutrition_score,
    vitality_score,
)

DATA = ROOT / "frontend" / "src" / "lib" / "demo" / "data.json"
SOUNDS = ROOT / "frontend" / "public" / "demo"
MOMENT = ROOT / "frontend" / "src" / "lib" / "demo" / "moment.json"
SECOND = DATA.with_name("second_reading.json")
DUBS = SOUNDS / "dubs.json"  # the moment in other languages: written by dub_demo.py, after a run
DAY = date(2027, 1, 4)  # any day: only the time of a call matters to the rules
# The parts of a note that the clock can take out.
SETTLED = ("breakfast_items", "lunch_items", "dinner_items", "skipped_meals")
GRADES = ("mood_score", "sleep_score")
# What follows from the answer about each dose, where a call has them.
FROM_ANSWERS = ("medicine_status", "medicines_taken", "medicines_pending")


def _clock(call: dict, days_ago: int = 0) -> datetime:
    return datetime.combine(DAY - timedelta(days=days_ago), time.fromisoformat(call["at"]))


def confirmed(person: dict) -> list[dict]:
    """The prescription confirmed as the form fills it in, dated to the newest call shown before."""
    document = person.get("document")
    before = [c for c in person["calls"] if not c.get("needs")]
    if not document or not before:
        return []
    on = (DAY - timedelta(days=before[0]["days_ago"])).isoformat()
    return [
        {
            "kind": "medicine",
            "title": m["name"],
            "slots": m["slots"],
            "starts_on": on,
            "ends_on": None,
        }
        for m in document["draft"]["medicines"]
    ]


def rebuild(call: dict, reminders: list[dict]) -> None:
    """Recompute, in place, what the app makes of one recorded call."""
    log, trend = call["log"], call["trend"]
    if not trend:
        return
    said = {k: v for k, v in log.items() if k in HealthReport.model_fields and v is not None}
    said.pop("medicine_answers", None)  # the call's own list, below, is the source
    said |= {score: trend[score] or 0 for score in GRADES}
    report = HealthReport(**said, medicine_answers=call.get("medicine_answers", []))
    at = _clock(call, call["days_ago"])
    known = reminders if call.get("needs") else []
    # Preserve the recorded historical values. Never feed them into new-call settlement.
    settled = call_plan.settle(report, at, {"reminders": known})
    if known:
        answers = doses.with_days(call.get("medicine_answers", []), at.isoformat(), known, "UTC")
        missing = [a.model_dump() for a in settled.medicine_answers if a.answer == doses.NO_ANSWER]
        answers = doses.newer_wins(missing, answers)
        status, taken, pending = doses.tally(answers)
        report = HealthReport.model_validate(settled.model_dump() | dict(
            medicine_answers=answers, medicine_status=status, medicines_taken=taken, medicines_pending=pending))
    else:
        report = settled.model_copy(update={key: getattr(report, key) for key in ("medicine_status", "medicines_taken")})

    # The grades go with the note, as the API sends them: the week is coloured by them.
    log.update({key: getattr(report, key) for key in (*SETTLED, *FROM_ANSWERS, *GRADES)})
    if report.medicine_answers:  # as the API sends them: the dashboard reads which dose was missed
        # The demo's calls move with the day it is opened, so each dose's day is kept relative.
        log["medicine_answers"] = [
            answer.model_dump(exclude={"day"})
            | {"days_before": (at.date() - date.fromisoformat(answer.day)).days}
            for answer in report.medicine_answers
        ]
    log["vitality_score"] = vitality_score(report)
    trend.update(
        nutrition_score=nutrition_score(report),
        medication_score=medication_score(report),
        concerns_count=len(report.concerns),
    )


def _said_by_the_companion(call: dict) -> str:
    return " ".join(t for t in call["transcript"].split("\n") if t.startswith("Assistant:"))


def story_problems(person: dict) -> list[str]:
    """A call may name a medicine only once the document it came from has been confirmed."""
    document = person.get("document")
    waiting = [c for c in person["calls"] if c.get("needs")]
    if not document:
        return [f"{c['key']} needs a document {person['name']} does not have" for c in waiting]

    medicines = document["draft"]["medicines"]
    before = [c for c in person["calls"] if not c.get("needs")]
    problems = [
        f"{call['key']} names {m['name']} before the prescription is confirmed"
        for call in before
        for m in medicines
        if m["name"] in _said_by_the_companion(call)
    ]
    if not waiting or not before:
        return problems + [f"{person['name']} needs a call before and after confirming"]

    for call in waiting:
        at = _clock(call, call["days_ago"])
        asked = doses.to_ask(doses.due(confirmed(person), at), at.date())
        names = [entry.partition(" (")[0] for entry in asked]
        if not names:
            problems.append(f"{call['key']}: the app would ask about no medicine")
        problems += [
            f"{call['key']}: the app would ask about {name}, but the call does not"
            for name in names
            if name not in _said_by_the_companion(call)
        ]
        problems += [
            f"{call['key']} asks about {m['name']}, which the app would not"
            for m in medicines
            if m["name"] not in names and m["name"] in _said_by_the_companion(call)
        ]
    return problems


def caption_problems(person: dict) -> list[str]:
    """Each recording the demo plays is captioned, turn by turn, and the captions are its own."""
    problems = []
    for call in person["calls"]:
        if call["days_ago"]:
            continue
        key, captions = call["key"], call.get("captions")
        if not captions:
            problems.append(f"{key} has a recording and no captions")
            continue
        sound = hashlib.sha256((SOUNDS / f"{key}.m4a").read_bytes()).hexdigest()
        if sound != captions["recording_sha256"]:
            problems.append(f"{key}: the captions were timed on another recording")
        turns = len(call["transcript"].split("\n"))
        if not turns == len(captions["spans"]) == len(captions["english"]):
            problems.append(f"{key}: {turns} turns need {turns} timed captions")
        times = [moment for span in captions["spans"] for moment in span]
        if times != sorted(set(times)):
            problems.append(f"{key}: the captions are out of order or overlap")
    return problems


def asked_problems(person: dict) -> list[str]:
    """A first sentence said in the companion's own voice is a captioned turn of hers that names it."""
    problems = []
    for call in person["calls"]:
        if not (asked := call.get("asked")):
            continue
        turns, turn = call["transcript"].split("\n"), asked["turn"]
        spans = call.get("captions", {}).get("spans", [])
        if call["days_ago"] or not 0 <= turn < min(len(turns), len(spans)):
            problems.append(f"{call['key']}: the question asked is not a turn of a recording")
        elif not (turns[turn].startswith("Assistant: ") and asked["tablet"] in turns[turn]):
            problems.append(f"{call['key']}: turn {turn} is not the companion asking about {asked['tablet']}")
    return problems


def moment_problems(person: dict) -> list[str]:
    """The stretch of a call that the first step plays is cut from the recording there is now."""
    moment = json.loads(MOMENT.read_text(encoding="utf-8"))
    call = next((c for c in person["calls"] if c["key"] == moment["call"]), None)
    if not call:
        return []
    problems = [
        f"{MOMENT.name}: {name} has changed since it was cut. Run scripts/cut_moment.py."
        for name, wanted in ((f"{moment['call']}.m4a", "recording_sha256"), (f"{moment['call']}-moment.m4a", "sha256"))
        if hashlib.sha256((SOUNDS / name).read_bytes()).hexdigest() != moment[wanted]
    ]
    spans = call["captions"]["spans"]
    first, last = moment["turns"][0], moment["turns"][-1]
    before = spans[first - 1][1] if first else 0
    after = spans[last + 1][0] if last + 1 < len(spans) else float("inf")
    if not (before < moment["from"] <= spans[first][0] and spans[last][1] <= moment["to"] < after):
        problems.append(f"{MOMENT.name}: the cut must hold turns {first} to {last}, and no other turn")
    return problems


CHOOSERS = ("hand", "sarvam-prism", "clef")


def quote_problems(person: dict) -> list[str]:
    """A quote is a line the parent said, for a worry the note has, and says who chose it."""
    problems = []
    for call in person["calls"]:
        key, quoted = call["key"], call["log"].get("evidence", [])
        worries = evidence.worries(call["log"])
        if [entry["concern"] for entry in quoted] != worries:
            problems.append(f"{key}: each worry needs one entry in evidence, in order")
        said = evidence.parent_lines(call["transcript"]).values()
        problems += [
            f"{key}: line {entry['line']} is not one the parent said"
            for entry in quoted
            if entry["line"] is not None and entry["line"] not in said
        ]
        chooser = call.get("evidence_by")
        if quoted and chooser not in CHOOSERS:
            problems.append(f"{key}: evidence_by must say who chose the quotes, not {chooser!r}")
        if family := call["log"].get("family_line"):
            if family["line"] not in said:
                problems.append(f"{key}: the line for the family is not one the parent said")
            if call.get("family_line_by") not in CHOOSERS:
                problems.append(f"{key}: family_line_by must say who chose the line")
    return problems


def compared(data: dict, saved: dict) -> str:
    """The sample prescription's second readings, with what comparing each with the first gives."""
    document = next(p["document"] for p in data["people"] if p.get("document"))

    def with_comparison(reading: dict) -> dict:
        looked = {"by": reading["by"], "why_not": None, "medicines": reading["medicines"]}
        draft = prescriptions.with_second(document["draft"], looked)
        if draft["second"]["why_not"]:
            raise ValueError(f"the reading by {reading['by']} could not be compared")
        return reading | {"compared": draft["medicines"], "also": draft["second"]["also"]}

    saved = {key: with_comparison(reading) if reading else None for key, reading in saved.items()}
    return json.dumps(saved, ensure_ascii=False, indent=1) + "\n"


def clip_turns(data: dict, moment: dict) -> list[dict]:
    """Who speaks when in the clip the landing page plays, on the clip's own clock."""
    call = next(c for p in data["people"] for c in p["calls"] if c["key"] == moment["call"])
    turns = call["transcript"].split("\n")
    spans = call["captions"]["spans"]
    return [
        {
            "asha": turns[turn].startswith("Assistant:"),
            "start": round(spans[turn][0] - moment["from"], 2),
            "end": round(spans[turn][1] - moment["from"], 2),
        }
        for turn in moment["turns"]
    ]


def dubs(data: dict, saved: dict) -> str:
    """The dubs that still belong to the clip there is now, with its turns. A new cut drops them."""
    moment = json.loads(MOMENT.read_text(encoding="utf-8"))
    kept = saved.get("dubs", {}) if saved.get("clip_sha256") == moment["sha256"] else {}
    now = {"clip_sha256": moment["sha256"], "turns": clip_turns(data, moment), "dubs": kept}
    return json.dumps(now, ensure_ascii=False, indent=1) + "\n"


def dub_problems(saved: dict, folder: Path) -> list[str]:
    """Each dub the demo offers has its own sound file, as it was made."""
    problems = []
    for language, dub in saved.get("dubs", {}).items():
        sound = folder / dub["file"]
        if not sound.is_file() or hashlib.sha256(sound.read_bytes()).hexdigest() != dub["sha256"]:
            problems.append(f"{DUBS.name}: the sound of the {language} dub is missing or changed")
    return problems


def main(check: bool) -> int:
    recorded = DATA.read_text(encoding="utf-8")
    data = json.loads(recorded)
    for person in data["people"]:
        for call in person["calls"]:
            rebuild(call, confirmed(person))
    rebuilt = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    problems = [
        problem
        for person in data["people"]
        for find in (story_problems, caption_problems, moment_problems, asked_problems, quote_problems)
        for problem in find(person)
    ]

    second = json.loads(SECOND.read_text(encoding="utf-8"))
    dubbed = json.loads(DUBS.read_text(encoding="utf-8")) if DUBS.exists() else {}
    problems += dub_problems(dubbed, SOUNDS) if dubbed else []
    for path, now in ((DATA, rebuilt), (SECOND, compared(data, second)), (DUBS, dubs(data, dubbed))):
        if path.exists() and now == path.read_text(encoding="utf-8"):
            continue
        if check:
            problems.append(f"{path.name} is not what the app's rules give: run scripts/rebuild_demo.py")
        else:
            path.write_text(now, encoding="utf-8")
            print(f"Rewrote {path.name}.")
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv[1:]))
