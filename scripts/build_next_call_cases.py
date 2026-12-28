#!/usr/bin/env python3
"""Write the cases that the server's call plan and the dashboard's copy of it must both give.

    backend/.venv/bin/python scripts/build_next_call_cases.py           # rewrite the cases
    backend/.venv/bin/python scripts/build_next_call_cases.py --check   # fail if they are stale

The answers in backend/tests/fixtures/next_call.json come from `call_plan.plan_call`, the code a
real call uses. frontend/src/lib/nextCall.ts has to give the same ones.
"""

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import pytz  # noqa: E402

from app.services import call_plan  # noqa: E402

CASES = ROOT / "backend" / "tests" / "fixtures" / "next_call.json"
ZONE = "Asia/Kolkata"
TODAY = date(2027, 1, 4)  # a Monday


def day(offset: int = 0) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def medicine(title: str, *slots: str, starts: int = -10, ends: int | None = None) -> dict:
    return {
        "kind": "medicine",
        "title": title,
        "slots": list(slots),
        "starts_on": day(starts),
        "ends_on": None if ends is None else day(ends),
    }


def visit(ahead: int, note: str = "Sugar test") -> dict:
    return {
        "kind": "follow_up",
        "title": note,
        "slots": [],
        "starts_on": day(-30),
        "ends_on": day(ahead),
    }


def known(*entries: str, **scores: int) -> dict:
    return {"coverage_report": {"known_today": list(entries)}, "raw_report": scores}


def answer(name: str, meal: str, said: str, offset: int = 0) -> dict:
    """What an earlier call heard of the dose of `meal`, `offset` days from today."""
    return {"name": name, "dose": meal, "answer": said, "day": day(offset)}


def heard(*answers: dict) -> dict:
    return {"doses_asked": list(answers)}


def left(name: str, meal: str, said: str, offset: int, *asked: int) -> dict:
    """A dose of the day `offset` that calls asked about `asked` days from today."""
    return answer(name, meal, said, offset) | {"asked_on": [day(n) for n in asked]}


BASANTI = [medicine("Metformin", "after_dinner", starts=-1), medicine("Amlodipine", "after_breakfast", starts=-1)]
TWO_AFTER_BREAKFAST = [medicine("Metformin", "after_breakfast"), medicine("Amlodipine", "after_breakfast")]
ALL_DAY = medicine(
    "Vitamin D", "before_breakfast", "before_lunch", "after_lunch", "before_dinner", "bedtime"
)


def inputs() -> list[tuple[str, str, dict]]:
    """A name, the time on the parent's clock, and what the server knows of them."""
    cases = [
        (f"nothing known at {clock}", clock, {})
        for clock in ("03:00", "04:00", "09:59", "10:00", "14:29", "14:30", "20:59", "21:00")
    ]
    taking = {"medicines_confirmed": True, "reminders": BASANTI}
    cases += [
        (f"the demo's prescription at {clock}", clock, taking)
        for clock in ("09:00", "09:29", "09:30", "09:45", "14:30", "21:29", "21:30", "23:59")
    ]
    cases += [
        ("ticked, nothing confirmed", "11:00", {"takes_medications": True}),
        ("confirmed, the box not ticked", "11:00", {"medicines_confirmed": True}),
        ("every time of day", "22:45", {"takes_medications": True, "reminders": [ALL_DAY]}),
        ("every time of day, the morning after", "09:00", {"reminders": [ALL_DAY]}),
        ("a course that has ended", "10:00", {"reminders": [medicine("Amoxicillin", "after_breakfast", ends=-2)]}),
        ("a course that ended yesterday", "10:00", {"reminders": [medicine("Amoxicillin", "after_dinner", ends=-1)]}),
        ("a course not yet started", "10:00", {"reminders": [medicine("Iron", "after_breakfast", starts=1)]}),
        ("a course that starts today", "10:00", {"reminders": [medicine("Iron", "after_breakfast", "after_dinner", starts=0)]}),
        ("when needed has no time", "10:00", {"reminders": [medicine("Paracetamol")]}),
        (
            "one medicine on two prescriptions",
            "10:00",
            {"reminders": [medicine("Metformin", "after_dinner"), medicine("metformin", "after_dinner", "after_breakfast")]},
        ),
        (
            "more medicines than a chat can hold",
            "10:00",
            {"reminders": [medicine(f"Tablet {n}", "after_breakfast") for n in range(1, 11)]},
        ),
        (
            "all taken this morning",
            "22:00",
            {
                **taking,
                **heard(
                    answer("Metformin", "dinner", "took it", -1),
                    answer("Amlodipine", "breakfast", "took it"),
                ),
            },
        ),
        (
            "all taken last night",
            "09:45",
            {**taking, **heard(answer("Metformin", "dinner", "took it", -1))},
        ),
        (
            "all taken, long ago",
            "09:45",
            {**taking, **heard(answer("Metformin", "dinner", "took it", -3))},
        ),
        (
            "one of two at the same meal is answered",
            "15:00",
            {
                "medicines_confirmed": True,
                "reminders": TWO_AFTER_BREAKFAST,
                **heard(answer("metformin", "breakfast", "took it")),
                "today_metrics": known("Lunch confirmed"),
            },
        ),
        (
            "forgotten is an answer, later is not",
            "15:00",
            {
                "medicines_confirmed": True,
                "reminders": TWO_AFTER_BREAKFAST,
                **heard(
                    answer("Metformin", "breakfast", "forgot it"),
                    answer("Amlodipine", "breakfast", "will take it later"),
                ),
            },
        ),
        (
            "a refused dose is not asked again",
            "10:00",
            {
                **taking,
                **heard(
                    answer("Metformin", "dinner", "refused it", -1),
                    answer("Amlodipine", "breakfast", "refused it"),
                ),
            },
        ),
        (
            "yesterday's answer does not cover today's dose",
            "10:00",
            {
                "reminders": TWO_AFTER_BREAKFAST,
                **heard(answer("Metformin", "breakfast", "took it", -1)),
            },
        ),
        (
            "an answer that fitted no dose settles none",
            "15:00",
            {
                "reminders": TWO_AFTER_BREAKFAST,
                **heard(answer("Amlodipine", "not said", "took it")),
            },
        ),
        ("a visit today", "10:00", {"reminders": [visit(0)]}),
        ("a visit tomorrow", "10:00", {"reminders": [visit(1, "")]}),
        ("a visit in three days", "10:00", {"reminders": [visit(3)]}),
        ("a visit in four days", "10:00", {"reminders": [visit(4)]}),
        ("a visit gone by", "10:00", {"reminders": [visit(-1)]}),
        ("the nearer of two visits", "10:00", {"reminders": [visit(2, "Eye test"), visit(1, "Blood test")]}),
        ("breakfast already known", "15:00", {"today_metrics": known("Breakfast discussed")}),
        ("sleep already known", "10:30", {"today_metrics": known(sleep_score=4)}),
        ("mood already known", "10:30", {"today_metrics": known(mood_score=2)}),
        (
            "medicine already taken today",
            "15:00",
            {"takes_medications": True, "today_metrics": known("Medicine taken", "Lunch discussed")},
        ),
        (
            "known, and a new dose since",
            "21:45",
            {
                **taking,
                "today_metrics": known("Medicine taken"),
                **heard(answer("Amlodipine", "breakfast", "took it")),
            },
        ),
        (
            "a dose line does not stand for its meal",
            "10:30",
            {**taking, **heard(answer("Amlodipine", "breakfast", "took it"))},
        ),
        *[
            (
                f"left open by yesterday's call: {said}",
                "10:00",
                {"reminders": TWO_AFTER_BREAKFAST, **heard(left("Metformin", "breakfast", said, -1, -1))},
            )
            for said in ("not verified", "no answer", "will take it later", "took it")
        ],
        (
            "asked on two days already, so left alone",
            "10:00",
            {
                "reminders": [medicine("Metformin", "after_dinner")],
                **heard(left("Metformin", "dinner", "no answer", -2, -2, -1)),
            },
        ),
        (
            "first asked this morning: not carried until tomorrow",
            "18:00",
            {
                "reminders": TWO_AFTER_BREAKFAST,
                **heard(left("Metformin", "breakfast", "no answer", -1, 0)),
            },
        ),
        (
            "a dose nobody asked about is not carried",
            "10:00",
            {"reminders": [medicine("Iron", "after_breakfast")]},
        ),
        (
            "the night before last, left open by yesterday's call",
            "10:00",
            {
                "reminders": [medicine("Metformin", "after_dinner")],
                **heard(left("Metformin", "dinner", "no answer", -2, -1)),
            },
        ),
        (
            "two of the family's questions are asked, and a third waits",
            "11:00",
            {
                "medicines_confirmed": True,
                "reminders": BASANTI,
                "questions": [
                    {"text": "Did the physio come?"},
                    {"text": "How was the wedding?"},
                    {"text": "Did you water the plants?"},
                ],
            },
        ),
        (
            "medicine taken, and no dose has come round",
            "09:00",
            {
                "medicines_confirmed": True,
                "reminders": [medicine("Iron", "after_dinner", starts=0)],
                "today_metrics": known("Medicine taken"),
            },
        ),
    ]
    return cases


def build() -> str:
    cases = []
    for name, clock, parent in inputs():
        at = pytz.timezone(ZONE).localize(datetime.fromisoformat(f"{day()}T{clock}"))
        plan = call_plan.plan_call(parent, at)
        cases.append(
            {
                "name": name,
                "at": at.isoformat(),
                "parent": parent,
                "plan": {field: getattr(plan, field) for field in plan.__dataclass_fields__},
            }
        )
    about = (
        "What the next call asks about, as the server's call_plan gives it. Written by "
        "scripts/build_next_call_cases.py; frontend/src/lib/nextCall.ts has to agree."
    )
    body = ",\n".join("  " + json.dumps(case) for case in cases)
    return f'{{\n "about": {json.dumps(about)},\n "timeZone": "{ZONE}",\n "cases": [\n{body}\n ]\n}}\n'


def main(check: bool) -> int:
    written = build()
    if check:
        if CASES.read_text(encoding="utf-8") != written:
            print(f"{CASES.name} is stale: run scripts/build_next_call_cases.py", file=sys.stderr)
            return 1
        return 0
    CASES.write_text(written, encoding="utf-8")
    print(f"Wrote {len(json.loads(written)['cases'])} cases.")
    return 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv[1:]))
