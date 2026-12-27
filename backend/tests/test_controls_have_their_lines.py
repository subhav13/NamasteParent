"""A negative control breaks one line of the app and wants a check to fail. Once that line has been
rewritten the control breaks nothing, and only the hour-long run of them all would say so."""

import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / ".cursor/skills/verify-namasteparent/scripts"))

from negative_controls import CONTROLS  # noqa: E402


def stale(controls: list[tuple], repository: Path) -> list[str]:
    """The controls whose line is not in their file exactly once."""
    return [
        f"{rule}: {file}" for rule, _, file, line, _, _ in controls
        if (repository / file).read_text("utf-8").count(line) != 1
    ]


def test_every_control_still_has_its_line():
    assert len(CONTROLS) > 100, "the controls have moved"
    assert stale(CONTROLS, REPOSITORY) == []


def test_it_would_notice(tmp_path):
    (tmp_path / "app.py").write_text("one = 1\ntwice = 2\ntwice = 2\n")
    controls = [(rule, "leg", "app.py", line, "", "check") for rule, line in
                (("there", "one = 1"), ("rewritten", "one = 2"), ("ambiguous", "twice = 2"))]
    assert stale(controls, tmp_path) == ["rewritten: app.py", "ambiguous: app.py"]
