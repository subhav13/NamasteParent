import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.mark.parametrize("script", [
    "rebuild_demo.py",  # the demo's cards are what the app would give
    "build_next_call_cases.py",  # the browser is checked against today's Python
    "build_demo_trace.py",  # the pipeline shown to visitors is what the code sends
    "build_rehearsal.py",  # the rehearsal agent is the prompt of a real call
])
def test_what_the_demo_shows_matches_the_code(script):
    ran = subprocess.run([sys.executable, str(SCRIPTS / script), "--check"], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr or ran.stdout


def test_the_readme_says_whether_the_moment_has_been_dubbed():
    repository = SCRIPTS.parent
    saved = json.loads((repository / "frontend/public/demo/dubs.json").read_text(encoding="utf-8"))
    readme = " ".join((repository / "README.md").read_text(encoding="utf-8").split())
    assert ("No dub of the moment has been made yet" in readme) == (not saved["dubs"])


def test_the_readme_says_who_wrote_the_demos_second_reading():
    """Only our example is shown until a model has read the picture."""
    repository = SCRIPTS.parent
    saved = json.loads((repository / "frontend/src/lib/demo/second_reading.json").read_text(encoding="utf-8"))
    readme = " ".join((repository / "README.md").read_text(encoding="utf-8").split())
    assert ("no second model has read it" in readme) == (saved["recorded"] is None)
    assert saved["example"]["by"] == "hand"  # ours stays: it is what always has a choice to make
