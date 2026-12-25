#!/usr/bin/env python3
"""Launch, check, drive and tear down an isolated NamasteParent, keeping proof of each run.

    python verify.py run                  launch, doctor, drive everything, restore, clean up
    python verify.py launch | doctor | restore | cleanup | report
    python verify.py drive [leg or feature name ...]

Proof goes to .audit/proof/<run-id>/ at the repository root and is never deleted here.
"""

import argparse
import os
import re
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from proof import leg, ledger, now, read_json, write_json

REPO = Path(__file__).resolve().parents[4]
SCRIPTS = Path(__file__).resolve().parent
PROOF = REPO / ".audit" / "proof"
ENV_FILES = (".env", "frontend/.env.local")
# `next dev` writes these blocks into frontend/AGENTS.md on every start.
NEXT_WRITES = "frontend/AGENTS.md"
NEXT_BLOCK = re.compile(r"<!-- BEGIN:(nextjs-agent-[a-z]+) -->.*?<!-- END:\1 -->", re.DOTALL)
EXPECTED_KEYS = (
    "SUPABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_PUBLISHABLE_KEY", "CRON_SECRET",
    "SARVAM_API_KEY", "AGENT_ID", "AGENT_TOKEN", "PIOPIY_API_TOKEN", "PIOPIY_CALLER_ID",
    "PIOPIY_WEBHOOK_SECRET",
)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True).stdout.strip()


def port_free(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        with socket.socket(family) as probe:
            probe.settimeout(0.5)
            if probe.connect_ex((host, port)) == 0:
                return False
    return True


def pick_port(preferred: int, taken: set[int]) -> int:
    """The preferred port, or the next free one. Whatever holds a port is left alone."""
    for port in range(preferred, preferred + 50):
        if port not in taken and port_free(port):
            return port
    sys.exit(f"No free port near {preferred}.")


def fingerprint() -> dict:
    """Enough to show the local env files were not touched. Their content is never read here."""
    return {
        name: [(REPO / name).stat().st_size, (REPO / name).stat().st_mtime_ns]
        for name in ENV_FILES if (REPO / name).exists()
    }


def read_text(name: str) -> str | None:
    path = REPO / name
    return path.read_text() if path.exists() else None


def put_back(before: str | None) -> str:
    """Undo what `next dev` added to its file. Anything else written there is left alone."""
    after = read_text(NEXT_WRITES)
    if after == before:
        return "unchanged"
    own = lambda text: NEXT_BLOCK.sub("", text or "").strip()
    if after is None or own(after) != own(before):
        return "left as it is: it holds changes that are not Next's"
    if before is None:
        (REPO / NEXT_WRITES).unlink()
        return "removed: created by this run"
    (REPO / NEXT_WRITES).write_text(before)
    return "restored"


def started_at(pid: int) -> str:
    return subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


def group_members(pgid: int) -> list[int]:
    found = subprocess.run(["pgrep", "-g", str(pgid)], capture_output=True, text=True).stdout
    return [int(pid) for pid in found.split()]


def current() -> Path:
    pointer = PROOF / "LATEST"
    if not pointer.exists():
        sys.exit("No run yet: start with `launch`.")
    return PROOF / pointer.read_text().strip()


def spawn(run: Path, name: str, command: list[str], cwd: Path, env: dict) -> dict:
    log = (run / "logs" / f"{name}.log").open("w")
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                               start_new_session=True)
    ledger(run, "launch", " ".join(Path(c).name if c.startswith("/") else c for c in command),
           None, "started", f"logs/{name}.log")
    return {"name": name, "pid": process.pid, "started": started_at(process.pid)}


def wait_for(url: str, seconds: float, processes: list[dict]) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=10).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        if not all(group_members(p["pid"]) for p in processes):
            return False
        time.sleep(0.5)
    return False


def launch() -> bool:
    previous = PROOF / "LATEST"
    if previous.exists():
        state = read_json(PROOF / previous.read_text().strip() / "run.json", {})
        if any(group_members(p["pid"]) for p in state.get("processes", [])):
            sys.exit("A verification instance is still running: run `cleanup` first.")
    if not (REPO / "frontend" / "node_modules").exists():
        sys.exit("Install the frontend first: cd frontend && npm ci")

    sha, tree = git("rev-parse", "HEAD"), git("status", "--porcelain")
    next_file_before = read_text(NEXT_WRITES)
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{sha[:7]}"
    run = PROOF / run_id
    for folder in ("logs", "legs", "screenshots", "transcripts"):
        (run / folder).mkdir(parents=True, exist_ok=True)
    previous.write_text(run_id)

    preferred_api = int(os.environ.get("VERIFY_API_PORT", 8001))
    preferred_web = int(os.environ.get("VERIFY_WEB_PORT", 3000))
    api_port = pick_port(preferred_api, set())
    web_port = pick_port(preferred_web, {api_port})
    api, web = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{web_port}"

    # Only what a process needs to run: nothing from the caller's environment leaks in.
    base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
    frontend_env = base | {
        "NEXT_PUBLIC_API_URL": api,
        "NEXT_PUBLIC_SUPABASE_URL": api,  # these win over frontend/.env.local
        "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY": "verify-publishable-key",
        "NEXT_PUBLIC_ENABLE_GOOGLE_SIGN_IN": "false",
        "NEXT_TELEMETRY_DISABLED": "1",
    }
    processes = [
        spawn(run, "backend", [sys.executable, str(SCRIPTS / "harness_backend.py"),
                               "--port", str(api_port), "--web-port", str(web_port)], REPO, base),
        spawn(run, "frontend", ["npm", "run", "dev", "--", "-H", "127.0.0.1", "-p", str(web_port)],
              REPO / "frontend", frontend_env),
    ]
    write_json(run / "run.json", {
        "run_id": run_id, "started": now(), "code_sha": sha,
        "tree_clean": not tree, "tree": tree,
        "api": api, "web": web, "ports": {"api": api_port, "web": web_port},
        "preferred_ports": {"api": preferred_api, "web": preferred_web},
        "env_files": fingerprint(), "next_file_before": next_file_before, "processes": processes,
    })
    ready = wait_for(f"{api}/health", 60, processes) and wait_for(f"{web}/login", 120, processes)
    ledger(run, "launch", "readiness: GET /health and GET /login", 0 if ready else 1,
           "ok" if ready else "fail", "logs/")
    print(f"run {run_id}: api {api}, web {web}, ready={ready}")
    if not ready:
        cleanup()
    return ready


def env_report() -> dict:
    """Which keys the local .env has, by name. Values are never kept or shown."""
    path = REPO / ".env"
    if not path.exists():
        return {"present": False}
    pairs = dict(
        line.split("=", 1) for line in path.read_text().splitlines()
        if "=" in line and not line.startswith("#")
    )
    provider = pairs.get("VOICE_PROVIDER", "").strip().strip("\"'")
    return {
        "present": True,
        "populated": [k for k in EXPECTED_KEYS if pairs.get(k, "").strip()],
        "blank": [k for k in EXPECTED_KEYS if not pairs.get(k, "").strip()],
        "VOICE_PROVIDER": provider if provider in ("sarvam", "gemini_live") else "unrecognised",
    }


def doctor() -> bool:
    run = current()
    state = read_json(run / "run.json")
    checks = {}
    for process in state["processes"]:
        checks[f"{process['name']} process is ours and running"] = (
            bool(group_members(process["pid"])) and started_at(process["pid"]) == process["started"]
        )
    try:
        health = httpx.get(f"{state['api']}/health", timeout=10).json()
        harness = httpx.get(f"{state['api']}/__verify__/state", timeout=10).json()
        web = httpx.get(f"{state['web']}/login", timeout=60).status_code
    except httpx.HTTPError as error:
        health, harness, web = {}, {}, type(error).__name__
    report = env_report()
    checks |= {
        "backend healthy": health.get("status") == "ok",
        "VOICE_PROVIDER is sarvam": health.get("voice_provider") == "sarvam",
        "local scheduler": health.get("scheduler_backend") == "local",
        "database is the in-memory stand-in": harness.get("isolated") is True,
        "dashboard serves /login": web == 200,
        "code is the launched commit": git("rev-parse", "HEAD") == state["code_sha"],
        ".env keeps VOICE_PROVIDER=sarvam": report.get("VOICE_PROVIDER", "sarvam") == "sarvam",
    }
    healthy = all(checks.values())
    write_json(run / "doctor.json", {"ts": now(), "healthy": healthy, "checks": checks,
                                     "health": health, "local_env_keys": report})
    ledger(run, "doctor", "verify.py doctor", 0 if healthy else 1, "ok" if healthy else "fail", "doctor.json")
    for name, ok in checks.items():
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    if report.get("present"):
        print(f"  local .env keys populated: {', '.join(report['populated'])}")
        print(f"  local .env keys blank: {', '.join(report['blank']) or 'none'}")
    return healthy


def drive(names: list[str]) -> bool:
    import legs_web

    run = current()
    state = read_json(run / "run.json")

    def wanted(leg_name: str, feature: str) -> bool:
        return not names or any(n in (leg_name, feature) for n in names)

    scheduler, family, status = ("local-scheduler-and-retries", "add-family-and-schedule",
                                 "dashboard-family-status")
    api_names = dict(zip(legs_web.API_LEGS, [
        ("api-no-duplicate-scheduled-calls", scheduler), ("api-webhook-signature", scheduler),
        ("api-no-answer-retry-cap", scheduler), ("api-dropped-call-rung-once-more", scheduler),
        ("api-manual-call-outside-hours", family)]))
    ui_names = dict(zip(legs_web.UI_LEGS, [
        ("ui-dashboard-status", status), ("ui-dashboard-stale-status", status),
        ("ui-add-parent", family), ("ui-change-schedule", family), ("ui-check-in-now", family)]))

    known = {n for pair in (*api_names.values(), *ui_names.values()) for n in pair}
    known |= {"sarvam-voice-pipeline", "voice-round-trip", "voice-model-timeout-fallback",
              "voice-provider-fallback"}
    if unknown := sorted(set(names) - known):
        sys.exit(f"Unknown: {', '.join(unknown)}. Choose from: {', '.join(sorted(known))}")

    api = legs_web.Api(state["api"], run / "transcripts" / "api.jsonl")
    for function, (name, feature) in api_names.items():
        if wanted(name, feature):
            function(run, api)
    chosen = [f for f, (name, feature) in ui_names.items() if wanted(name, feature)]
    if chosen:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            ui = legs_web.Browser(playwright, state["web"], run)
            for function in chosen:
                function(run, api, ui)
            ui.browser.close()
    if not names or any(n == "sarvam-voice-pipeline" or n.startswith("voice-") for n in names):
        # The three voice legs run together: they share one fake server setup.
        command = [sys.executable, str(SCRIPTS / "legs_voice.py"), "--run", str(run)]
        base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
        with (run / "logs" / "voice.log").open("a") as log:
            code = subprocess.run(command, env=base, stderr=log, timeout=180).returncode
        ledger(run, "drive", "legs_voice.py", code, "ok" if code == 0 else "fail", "logs/voice.log")
        if code != 0:
            with leg(run, "voice-harness", "sarvam-voice-pipeline", [], []) as record:
                record.check("voice legs ran", False, f"exit {code}; see logs/voice.log")
    legs = read_json(run / "results.json", {"legs": {}})["legs"]
    return bool(legs) and all(entry["status"] == "pass" for entry in legs.values())


def restore() -> bool:
    run = current()
    state = read_json(run / "run.json")
    try:
        answer = httpx.post(f"{state['api']}/__verify__/restore", timeout=30).json()
    except httpx.HTTPError as error:
        ledger(run, "restore", "POST /__verify__/restore", 1, "fail", type(error).__name__)
        return False
    baseline = {"system_controls": 1, "users": 1}
    clean = answer["after"] == {"tables": baseline, "dials": 0, "timers": 0}
    evidence = read_json(run / "evidence-post-restore.json", {})
    evidence["data"] = {
        "restored_at": now(), "before_restore": answer["before"], "after_restore": answer["after"],
        "synthetic_rows_remaining": sum(answer["after"]["tables"].values()) - sum(baseline.values()),
        "clean": clean, "note": "The database is in memory and is discarded with the backend process.",
    }
    write_json(run / "evidence-post-restore.json", evidence)
    ledger(run, "restore", "POST /__verify__/restore", 0 if clean else 1, "ok" if clean else "fail",
           "evidence-post-restore.json")
    print(f"  restore: clean={clean}")
    return clean


def cleanup() -> bool:
    run = current()
    state = read_json(run / "run.json")
    stopped = []
    for process in state["processes"]:
        pid = process["pid"]
        # A group whose leader is someone else's reused pid is never signalled.
        ours = started_at(pid) in (process["started"], "")
        if ours and group_members(pid):
            os.killpg(pid, signal.SIGTERM)
            deadline = time.monotonic() + 10
            while group_members(pid) and time.monotonic() < deadline:
                time.sleep(0.2)
            if group_members(pid):
                os.killpg(pid, signal.SIGKILL)
                time.sleep(0.5)
        alive = group_members(pid) if ours else []
        stopped.append({"name": process["name"], "pid": pid, "still_running": alive})
    ports = {name: port_free(port) for name, port in state["ports"].items()}
    next_file = put_back(state["next_file_before"])
    evidence = read_json(run / "evidence-post-restore.json", {})
    evidence["processes"] = {
        "checked_at": now(), "stopped": stopped, "ports_free": ports,
        "local_env_files_unchanged": fingerprint() == state["env_files"],
        NEXT_WRITES: next_file,
        "tracked_tree_unchanged": git("status", "--porcelain") == state["tree"],
        "proof_kept": (run / "run.json").exists(),
    }
    write_json(run / "evidence-post-restore.json", evidence)
    clean = not any(p["still_running"] for p in stopped) and all(ports.values())
    ledger(run, "cleanup", "verify.py cleanup", 0 if clean else 1, "ok" if clean else "fail",
           "evidence-post-restore.json")
    print(f"  cleanup: processes stopped and ports free={clean}")
    return clean


def report() -> bool:
    run = current()
    state = read_json(run / "run.json")
    legs = read_json(run / "results.json", {"legs": {}})["legs"]
    health = read_json(run / "doctor.json", {})
    after = read_json(run / "evidence-post-restore.json", {})
    passed = sum(entry["status"] == "pass" for entry in legs.values())
    lines = [
        f"# Verification run {state['run_id']}", "",
        f"- Code: `{state['code_sha']}` ({'clean tree' if state['tree_clean'] else 'UNCOMMITTED changes'})",
        f"- Legs: {passed} of {len(legs)} passed",
        f"- Doctor: {'healthy' if health.get('healthy') else 'NOT healthy or not run'}",
        f"- Restore clean: {after.get('data', {}).get('clean', 'not run')}", "",
        "| Feature | Leg | Result | ms | Attempts | Failed checks |", "| --- | --- | --- | --- | --- | --- |",
    ]
    for name, entry in sorted(legs.items(), key=lambda item: (item[1]["feature"], item[0])):
        failed = "; ".join(c["name"] for c in entry["assertions"] if not c["ok"]) or entry.get("error", "")
        lines.append(f"| {entry['feature']} | {name} | {entry['status']} | {entry['duration_ms']} | "
                     f"{len(entry['attempts'])} | {failed} |")
    live = sorted({item for entry in legs.values() for item in entry["live"]})
    mocked = sorted({item for entry in legs.values() for item in entry["mocked"]})
    lines += ["", "## Live in this run", "", *[f"- {item}" for item in live],
              "", "## Mocked or stood in", "", *[f"- {item}" for item in mocked],
              "", "## Disclosed", "",
              "- No real Supabase, Sarvam or Piopiy service was contacted, and no phone rang.",
              "- Silero voice detection, real audio and the Gemini Live conversation are not exercised.",
              "- The webhook check is a shared secret header, not a signature over the body."]
    if state["ports"] != state["preferred_ports"]:
        ports = lambda p: f"api {p['api']}, web {p['web']}"
        lines.append(f"- Preferred ports ({ports(state['preferred_ports'])}) were not all free; "
                     f"this run used {ports(state['ports'])}.")
    replaced = [name for name, entry in legs.items() if len(entry["attempts"]) > 1]
    if replaced:
        lines.append(f"- Re-driven legs (earlier attempts kept in `legs/`): {', '.join(replaced)}.")
    lines += ["", "## Bundle", "",
              "`REPORT.md`, `show-me-your-work.tsv`, `results.json`, `evidence-post-restore.json`.",
              "Supporting: `legs/`, `screenshots/`, `transcripts/`, `logs/`, `doctor.json`, `run.json`."]
    (run / "REPORT.md").write_text("\n".join(lines) + "\n")
    ledger(run, "report", "verify.py report", 0, "ok", "REPORT.md")
    print(f"  report: {(run / 'REPORT.md').relative_to(REPO)} ({passed}/{len(legs)} legs passed)")
    return passed == len(legs) > 0


def everything() -> bool:
    if not launch():
        return False
    results = []
    try:
        results.append(doctor())
        results.append(drive([]))
        results.append(restore())
    finally:
        results.append(cleanup())
        results.append(report())
    return all(results)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("command", choices=["run", "launch", "doctor", "drive", "restore", "cleanup", "report"])
    parser.add_argument("names", nargs="*", help="leg or feature names for `drive`")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # keep order with the voice legs' output
    actions = {"run": everything, "launch": launch, "doctor": doctor, "restore": restore,
               "cleanup": cleanup, "report": report, "drive": lambda: drive(args.names)}
    sys.exit(0 if actions[args.command]() else 1)


if __name__ == "__main__":
    main()
