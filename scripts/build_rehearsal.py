#!/usr/bin/env python3
"""The rehearsal agent and its twelve calls, written from the prompt that real calls use.

    backend/.venv/bin/python scripts/build_rehearsal.py           # rewrite the files
    backend/.venv/bin/python scripts/build_rehearsal.py --check   # fail if one is stale

`agents/rehearsal/agent.md` is what a person pastes into Sarvam's console, `suite.json` is the body
`run_rehearsal.py` sends, and `frontend/public/demo/rehearsal.json` is what the demo lists, with
the marks of a run once there has been one. `pytest` runs the check.
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("CRON_SECRET", "not-used-to-write-files")

from app.services import rehearsal  # noqa: E402

AGENT = ROOT / "agents" / "rehearsal" / "agent.md"
SUITE = ROOT / "agents" / "rehearsal" / "suite.json"
LISTING = ROOT / "frontend" / "public" / "demo" / "rehearsal.json"


def _checked_again(results: dict) -> dict:
    """What our check makes of the saved lines today, not on the day of the run: the check changes."""
    languages = {case.key: case.language for case in rehearsal.CASES}
    for key, result in results.items():
        lines = result["lines"]
        now = rehearsal.review([(line["who"] == "asha", line["text"]) for line in lines], languages[key])
        for line, ours in zip(lines, now):
            line["now"] = ours
    return results


def listing_text(saved: str) -> str:
    """The list for the demo. Marks already there are kept while the instructions and the calls
    they were given for are the ones here, and all are of one agent version."""
    before = json.loads(saved) if saved else {}
    kept = before.get("results") if before.get("sha") == rehearsal.sha() else {}
    if len({result.get("version") for result in (kept or {}).values()}) > 1:
        raise ValueError("The marks in the list are of more than one agent version: remove them and run again.")
    return json.dumps(rehearsal.listing(_checked_again(kept or {}), before.get("versions")), ensure_ascii=False,
                      indent=1) + "\n"


def files() -> dict[Path, str]:
    saved = LISTING.read_text(encoding="utf-8") if LISTING.exists() else ""
    return {AGENT: rehearsal.agent(), SUITE: rehearsal.suite_text(), LISTING: listing_text(saved)}


def main(check: bool) -> int:
    stale = []
    for path, text in files().items():
        if (path.read_text(encoding="utf-8") if path.exists() else "") == text:
            continue
        stale.append(str(path.relative_to(ROOT)))
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    if check and stale:
        print(f"Not what the app's prompt gives: {', '.join(stale)}. Run scripts/build_rehearsal.py.", file=sys.stderr)
        return 1
    print("The rehearsal files match the app's prompt." if check else f"Wrote {', '.join(stale) or 'nothing'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv[1:]))
