"""The browser checks the same offsets, ownership, denied text and final decision."""

import json
from pathlib import Path

from app.services.urgency import analyze, without_denied_reports


def test_normalized_evidence():
    fixtures = Path(__file__).parent / "fixtures"
    cases = json.loads((fixtures / "urgency_evidence.json").read_text())
    assert set(json.loads((fixtures / "urgency.json").read_text())) <= {row[0] for row in cases}
    for text, disposition, denied, evidence in cases:
        result = analyze(text)
        assert result.disposition.name == disposition, text
        assert [text[start:end] for start, end in result.denied] == denied, text
        assert [[*e.span, *e.subject, e.role, e.subjectPolarity, e.reportPolarity,
                 e.assertion, e.urgentCandidate] for e in result.evidence] == evidence, text
        masked = without_denied_reports(text)
        for item in result.evidence:
            start, end = item.span
            expected = " " * (end - start) if item.assertion == "DENIED" else text[start:end]
            assert masked[start:end] == expected, text
