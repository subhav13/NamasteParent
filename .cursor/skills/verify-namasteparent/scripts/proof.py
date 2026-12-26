"""The proof bundle of one run: ledger, per-leg results and report."""

import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

LEDGER_HEADER = ("ts", "phase", "command", "exit_code", "status", "evidence")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def read_json(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n")


def ledger(run: Path, phase: str, command: str, exit_code, status: str, evidence: str = "") -> None:
    """Append one row. Rows are never edited: a replaced result gets a new `superseded` row."""
    path = run / "show-me-your-work.tsv"
    cells = [now(), phase, command, "" if exit_code is None else str(exit_code), status, evidence]
    cells = [" ".join(str(c).split()) for c in cells]
    cells = [f"'{c}" if c and c[0] in "=+-@" else c for c in cells]  # not a spreadsheet formula
    with path.open("a") as out:
        if out.tell() == 0:
            out.write("\t".join(LEDGER_HEADER) + "\n")
        out.write("\t".join(cells) + "\n")


class Leg:
    def __init__(self, run: Path, name: str, feature: str, live: list[str], mocked: list[str]):
        self.run = run
        self.data = {
            "leg": name, "feature": feature, "started": now(), "status": "fail",
            "live": live, "mocked": mocked, "assertions": [], "http": [],
            "db_before": None, "db_after": None, "sarvam": {}, "webhook": {}, "artifacts": [],
        }

    def check(self, name: str, ok: bool, observed="") -> None:
        # As it was at this moment: a list a page is still filling would rewrite the evidence later.
        seen = json.loads(json.dumps(observed, default=str))
        self.data["assertions"].append({"name": name, "ok": bool(ok), "observed": seen})

    def equal(self, name: str, observed, expected) -> None:
        self.check(name, observed == expected, {"observed": observed, "expected": expected})

    def save(self, seconds: float, command: str) -> bool:
        name = self.data["leg"]
        results_path = self.run / "results.json"
        results = read_json(results_path, {"legs": {}})
        entry = results["legs"].get(name, {"attempts": []})
        number = len(entry["attempts"]) + 1
        checks = self.data["assertions"]
        passed = bool(checks) and all(c["ok"] for c in checks) and "error" not in self.data
        self.data |= {"status": "pass" if passed else "fail", "duration_ms": round(seconds * 1000)}
        artifact = f"legs/{name}.attempt{number}.json"
        write_json(self.run / artifact, self.data)  # every attempt is kept, failed ones too
        for earlier in entry["attempts"]:
            if not earlier["superseded"]:
                earlier["superseded"] = True
                ledger(self.run, "drive", f"replace {name}", None, "superseded", earlier["file"])
        entry["attempts"].append({"file": artifact, "status": self.data["status"], "superseded": False})
        results["legs"][name] = entry | self.data
        write_json(results_path, results)
        ledger(self.run, "drive", command, 0 if passed else 1, self.data["status"], artifact)
        failed = [c["name"] for c in checks if not c["ok"]]
        print(f"  {'PASS' if passed else 'FAIL'}  {name}"
              + ("" if passed else f": {self.data.get('error') or ', '.join(failed)}"))
        return passed


@contextmanager
def leg(run: Path, name: str, feature: str, live: list[str], mocked: list[str]):
    """Record a leg whatever happens inside it, including a crash."""
    record, start = Leg(run, name, feature, live, mocked), time.monotonic()
    try:
        yield record
    except Exception as error:  # a failed step is a result, not a reason to lose the proof
        record.data["error"] = f"{type(error).__name__}: {str(error)[:400]}"
    finally:
        record.save(time.monotonic() - start, f"drive {name}")
