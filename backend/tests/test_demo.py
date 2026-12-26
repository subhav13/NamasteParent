import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.mark.parametrize("script", [
    "rebuild_demo.py",  # the demo's cards are what the app would give
    "build_next_call_cases.py",  # the browser is checked against today's Python
    "build_demo_trace.py",  # the pipeline shown to visitors is what the code sends
])
def test_what_the_demo_shows_matches_the_code(script):
    ran = subprocess.run([sys.executable, str(SCRIPTS / script), "--check"], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr or ran.stdout
