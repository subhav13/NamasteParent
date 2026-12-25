"""A forgotten dose reads the same on the chart, the score, the coverage and the headline.

The rows are shared with the dashboard's own test of its headline.
"""

import json
from pathlib import Path

import pytest

from app.services.metrics_service import build_coverage, medication_score, vitality_score
from app.services.summarize import ExtractedReport, to_report

CASES = json.loads((Path(__file__).parent / "fixtures" / "medicine_agreement.json").read_text())["cases"]
DOSES = ("dinner", "breakfast")


@pytest.mark.parametrize("case", CASES, ids=lambda case: " then ".join(case["said"]))
def test_every_screen_agrees_about_the_dose(case):
    medicines = [
        {"name": "BP tablet", "dose": dose, "answer": answer}
        for dose, answer in zip(DOSES, case["said"])
    ]
    found = ExtractedReport(summary="Asha was asked about the tablet.", medicines=medicines)
    report = to_report(found)
    report.vitality_score = vitality_score(report)
    coverage = build_coverage(report, takes_medications=True)

    assert (report.medicine_status, report.medicines_pending) == (case["status"], case["pending"])
    assert medication_score(report) == case["chart"]
    assert report.vitality_score == case["vitality"]
    assert coverage["red_flags"] == case["flags"]
    assert "Medicines" not in coverage["missing"]  # it was answered
