import subprocess
import sys
from pathlib import Path

REBUILD = Path(__file__).resolve().parents[2] / "scripts" / "rebuild_demo.py"


def test_the_demo_shows_only_what_the_app_would_give():
    ran = subprocess.run([sys.executable, str(REBUILD), "--check"], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr
