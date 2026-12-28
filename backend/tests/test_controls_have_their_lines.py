"""A negative control breaks one line of the app and wants a check to fail. Once that line has been
rewritten the control breaks nothing, and once that check has been renamed it waits for nothing:
only the hour-long run of them all would say so."""

import ast
import re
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


def unrecorded(controls: list[tuple], harness: Path) -> list[str]:
    """The controls that wait for a check no leg records under that name, written out or as an
    f-string."""
    written, filled = [], []
    for script in harness.glob("*.py"):
        if script.name == "negative_controls.py":
            continue
        for node in ast.walk(ast.parse(script.read_text("utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                written.append(node.value)
            elif isinstance(node, ast.JoinedStr):
                texts = [part.value if isinstance(part, ast.Constant) else None for part in node.values]
                if sum(len(text) for text in texts if text) >= 7:  # not an f-string that fits anything
                    filled.append(re.compile("".join(".+" if t is None else re.escape(t) for t in texts)))
    return [
        f"{rule}: {check}" for rule, _, _, _, _, check in controls
        if not any(check in text for text in written) and not any(name.search(check) for name in filled)
    ]


def test_every_control_waits_for_a_check_a_leg_records():
    assert unrecorded(CONTROLS, REPOSITORY / ".cursor/skills/verify-namasteparent/scripts") == []


def test_it_would_notice_a_renamed_check(tmp_path):
    (tmp_path / "legs.py").write_text(
        'record.check("the one that is there", True)\nrecord.check(f"{code}: asked in its own code", True)\n')
    controls = [(rule, "leg", "app.py", "", "", check) for rule, check in
                (("written", "one that is there"), ("filled", "od-IN: asked in its own code"),
                 ("renamed", "the one that was there"))]
    assert unrecorded(controls, tmp_path) == ["renamed: the one that was there"]


def test_every_control_still_has_its_line():
    assert len(CONTROLS) > 100, "the controls have moved"
    assert stale(CONTROLS, REPOSITORY) == []


def test_it_would_notice(tmp_path):
    (tmp_path / "app.py").write_text("one = 1\ntwice = 2\ntwice = 2\n")
    controls = [(rule, "leg", "app.py", line, "", "check") for rule, line in
                (("there", "one = 1"), ("rewritten", "one = 2"), ("ambiguous", "twice = 2"))]
    assert stale(controls, tmp_path) == ["rewritten: app.py", "ambiguous: app.py"]
