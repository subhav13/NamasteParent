"""A forgotten dose reads the same on the chart, the score, the coverage and the headline.

The rows are shared with the dashboard's own test of its headline.
"""

import json
from datetime import datetime
from functools import reduce
from pathlib import Path

import pytest

from app.schemas import HealthReport
from app.services import doses
from app.services.metrics_service import (
    build_coverage,
    medication_score,
    merge_reports,
    vitality_score,
)
from app.utils.scheduling import metrics_date

SHARED = json.loads((Path(__file__).parent / "fixtures" / "medicine_agreement.json").read_text())
CASES = SHARED["cases"]
DOSES = ("dinner", "breakfast")


@pytest.mark.parametrize("case", CASES, ids=lambda case: " then ".join(case["said"]))
def test_every_screen_agrees_about_the_dose(case):
    medicines = [
        {"name": "BP tablet", "dose": dose, "answer": answer}
        for dose, answer in zip(DOSES, case["said"])
    ]
    # Includes saved historical answers and a code-only state the reader cannot supply.
    report = _report(medicines)
    report.vitality_score = vitality_score(report)
    coverage = build_coverage(report, takes_medications=True)

    assert (report.medicine_status, report.medicines_pending) == (case["status"], case["pending"])
    assert medication_score(report) == case["chart"]
    assert report.vitality_score == case["vitality"]
    assert coverage["red_flags"] == case["flags"]
    if case["said"] == ["not verified"]:
        assert coverage["pending"] == ["Medicines asked, not verified"]
        assert not coverage["known_today"]
    assert "Medicines" not in coverage["missing"]  # it was answered


def _report(answers: list[dict]) -> HealthReport:
    status, taken, pending = doses.tally(answers)
    return HealthReport(
        medicine_status=status,
        medicines_taken=taken,
        medicines_pending=pending,
        medicine_answers=answers,
    )


@pytest.mark.parametrize("case", SHARED["merges"])
def test_two_calls_of_a_day_add_up_as_the_dashboard_adds_them(case):
    merged = reduce(
        lambda older, newer: merge_reports(older.model_dump(), newer), map(_report, case["calls"])
    )
    assert (merged.medicine_status, merged.medicines_taken, merged.medicines_pending) == (
        case["status"],
        case["taken"],
        case["pending"],
    )


@pytest.mark.parametrize("moment,zone,day", SHARED["days"])
def test_the_dashboard_counts_a_call_towards_the_same_day(moment, zone, day):
    assert metrics_date(zone, datetime.fromisoformat(moment.replace("Z", "+00:00"))) == day
