#!/usr/bin/env python3
"""Launch, check, drive and tear down an isolated NamasteParent, keeping proof of each run.

    python verify.py run                  launch, doctor, drive everything, restore, clean up
    python verify.py launch | doctor | restore | cleanup | report
    python verify.py drive [leg or feature name ...]

Proof goes to .audit/proof/<run-id>/ at the repository root and is never deleted here.
"""

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from proof import leg, ledger, now, read_json, write_json

REPO = Path(__file__).resolve().parents[4]
SCRIPTS = Path(__file__).resolve().parent
PROOF = REPO / ".audit" / "proof"
ENV_FILES = (".env", "frontend/.env.local")
EXPECTED_KEYS = (
    "JWT_SECRET", "CRON_SECRET", "SARVAM_API_KEY", "AGENT_ID", "AGENT_TOKEN",
    "PIOPIY_API_TOKEN", "PIOPIY_CALLER_ID", "PIOPIY_WEBHOOK_SECRET", "CLOUDFLARE_API_TOKEN",
)
LIVE_D1_VARIABLES = ("VERIFY_D1_ACCOUNT_ID", "VERIFY_D1_DATABASE_ID", "VERIFY_D1_API_TOKEN")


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


def build_dashboard(run: Path, scratch: Path, api: str, env: dict, log_name: str = "build") -> bool:
    """`next build` writes frontend/out; it is moved aside, and any earlier one put back."""
    out, earlier = REPO / "frontend" / "out", scratch / "earlier-out"
    if out.exists():
        shutil.move(out, earlier)
    try:
        with (run / "logs" / f"{log_name}.log").open("w") as log:
            code = subprocess.run(
                ["npm", "run", "build"], cwd=REPO / "frontend", stdout=log,
                stderr=subprocess.STDOUT, timeout=600,
                env=env | {"NEXT_PUBLIC_API_URL": api, "NEXT_TELEMETRY_DISABLED": "1"},
            ).returncode
        if code == 0:
            shutil.move(out, scratch / "site")
    finally:
        if earlier.exists():
            shutil.rmtree(out, ignore_errors=True)  # only ever this build's own leftovers
            shutil.move(earlier, out)
    ledger(run, "launch", "npm run build (static export)", code, "ok" if code == 0 else "fail",
           f"logs/{log_name}.log")
    return code == 0


def launch(web: bool = True, live_d1: bool = False) -> bool:
    previous = PROOF / "LATEST"
    if previous.exists():
        state = read_json(PROOF / previous.read_text().strip() / "run.json", {})
        if any(group_members(p["pid"]) for p in state.get("processes", [])):
            sys.exit("A verification instance is still running: run `cleanup` first.")
    if web and not (REPO / "frontend" / "node_modules").exists():
        sys.exit("Install the frontend first: cd frontend && npm ci")
    if live_d1 and (missing := [n for n in LIVE_D1_VARIABLES if not os.environ.get(n)]):
        sys.exit(f"--live-d1 needs {', '.join(missing)}.")

    sha, tree = git("rev-parse", "HEAD"), git("status", "--porcelain")
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{sha[:7]}"
    run = PROOF / run_id
    for folder in ("logs", "legs", "screenshots", "transcripts"):
        (run / folder).mkdir(parents=True, exist_ok=True)
    previous.write_text(run_id)
    # Databases and the built site: the run's scratch, removed at cleanup. Not proof.
    scratch = Path(tempfile.mkdtemp(prefix="namasteparent-verify-"))

    preferred = {"api": int(os.environ.get("VERIFY_API_PORT", 8001)),
                 "api_d1": int(os.environ.get("VERIFY_D1_PORT", 8002)),
                 "web": int(os.environ.get("VERIFY_WEB_PORT", 3000))}
    ports: dict[str, int] = {}
    for name, port in preferred.items():
        ports[name] = pick_port(port, set(ports.values()))
    url = {name: f"http://127.0.0.1:{port}" for name, port in ports.items()}

    # Only what a process needs to run: nothing from the caller's environment leaks in.
    base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
    harness = [sys.executable, str(SCRIPTS / "harness_backend.py"), "--web-port", str(ports["web"])]
    processes = [
        spawn(run, "backend", [*harness, "--port", str(ports["api"]), "--data", str(scratch)],
              REPO, base),
        spawn(run, "backend-d1",
              [*harness, "--port", str(ports["api_d1"]), "--data", str(scratch), "--db", "d1",
               *(["--live-d1"] if live_d1 else [])], REPO,
              base | ({n: os.environ[n] for n in LIVE_D1_VARIABLES} if live_d1 else {})),
    ]
    state = {
        "run_id": run_id, "started": now(), "code_sha": sha, "tree_clean": not tree, "tree": tree,
        "api": url["api"], "api_d1": url["api_d1"], "web": url["web"] if web else None,
        "ports": ports, "preferred_ports": preferred, "scratch": str(scratch), "live_d1": live_d1,
        "env_files": fingerprint(), "processes": processes,
    }
    write_json(run / "run.json", state)
    ready = True
    if web:
        ready = build_dashboard(run, scratch, url["api"], base)
        if ready:
            processes.append(spawn(
                run, "web", [sys.executable, str(SCRIPTS / "pages_server.py"), "--root",
                             str(scratch / "site"), "--port", str(ports["web"])], REPO, base))
            write_json(run / "run.json", state)
    urls = [f"{url['api']}/health", f"{url['api_d1']}/health", *([f"{url['web']}/login"] if web else [])]
    ready = ready and all(wait_for(u, 90, processes) for u in urls)
    ledger(run, "launch", "readiness: GET /health (both backends) and GET /login",
           0 if ready else 1, "ok" if ready else "fail", "logs/")
    print(f"run {run_id}: api {url['api']}, api on d1 {url['api_d1']}, web {state['web']}, ready={ready}")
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
    healths = {}
    wanted = {"api": "sqlite", "api_d1": "d1 (live scratch)" if state["live_d1"] else "d1 (stand-in)"}
    for name, database in wanted.items():
        try:
            health = healths[name] = httpx.get(f"{state[name]}/health", timeout=10).json()
            harness = httpx.get(f"{state[name]}/__verify__/state", timeout=30).json()
        except httpx.HTTPError:
            health, harness = {}, {}
        checks |= {
            f"{database}: backend healthy": health.get("status") == "ok",
            f"{database}: VOICE_PROVIDER is sarvam": health.get("voice_provider") == "sarvam",
            f"{database}: local scheduler": health.get("scheduler_backend") == "local",
            f"{database}: the run's own database": (
                harness.get("isolated") is True and harness.get("database") == database
            ),
        }
    if state["web"]:
        try:
            web = httpx.get(f"{state['web']}/login", timeout=30).status_code
        except httpx.HTTPError as error:
            web = type(error).__name__
        checks["dashboard serves /login"] = web == 200
    report = env_report()
    checks |= {
        "code is the launched commit": git("rev-parse", "HEAD") == state["code_sha"],
        ".env keeps VOICE_PROVIDER=sarvam": report.get("VOICE_PROVIDER", "sarvam") == "sarvam",
    }
    healthy = all(checks.values())
    write_json(run / "doctor.json", {"ts": now(), "healthy": healthy, "checks": checks,
                                     "health": healths, "local_env_keys": report})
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
    accounts, databases = "accounts-and-sign-in", "database-backends"
    translation, documents = "languages-and-translation", "prescriptions-and-reminders"
    api_names = dict(zip(legs_web.API_LEGS, [
        ("api-no-duplicate-scheduled-calls", scheduler), ("api-webhook-signature", scheduler),
        ("api-no-answer-retry-cap", scheduler), ("api-dropped-call-rung-once-more", scheduler),
        ("api-manual-call-outside-hours", family), ("api-one-winner", databases),
        ("api-restart-keeps-retry", databases), ("api-database-outage", databases),
        ("api-sign-in", accounts), ("api-user-isolation", accounts),
        ("api-database-rules", databases), ("api-outage-at-call-end", databases),
        ("api-lost-answer", databases), ("api-older-database-upgrade", translation),
        ("api-languages", translation), ("api-translate", translation),
        ("api-prescriptions", documents), ("api-family-calls", status),
        ("api-note-evidence", status), ("api-dose-answers", documents),
        ("api-speech", translation), ("api-questions", "ask-her"), ("api-second-reader", documents),
        ("api-dubbing", "judge-demo"), ("api-voice-agents", "rehearsal")], strict=True))
    ui_names = dict(zip(legs_web.UI_LEGS, [
        ("ui-dashboard-status", status), ("ui-dashboard-stale-status", status), ("ui-care-brief", status),
        ("ui-care-truth", status),
        ("ui-add-parent", family), ("ui-change-schedule", family), ("ui-check-in-now", family),
        ("ui-register-and-sign-in", accounts), ("ui-languages-and-translate", translation),
        ("ui-prescription", documents), ("ui-judge-demo", "judge-demo"), ("ui-no-server", "judge-demo"),
        ("harness-quiet", "test-harness"), ("ui-ask-her", "ask-her"), ("ui-two-readers", documents),
        ("ui-dubbed-moment", "judge-demo"), ("ui-before-the-page-is-ready", accounts),
        ("ui-hard-calls", "rehearsal")], strict=True))

    known = {n for pair in (*api_names.values(), *ui_names.values()) for n in pair}
    known |= {"sarvam-voice-pipeline", "voice-round-trip", "voice-model-timeout-fallback",
              "voice-provider-fallback", "voice-ten-languages", "voice-medicine-reminders",
              "voice-call-plan", "voice-spoken-guard", "voice-medicine-boundary", "voice-family-question"}
    if unknown := sorted(set(names) - known):
        sys.exit(f"Unknown: {', '.join(unknown)}. Choose from: {', '.join(sorted(known))}")

    transcript = run / "transcripts" / "api.jsonl"
    api = legs_web.Api(state["api"], transcript)
    for target in (api, legs_web.Api(state["api_d1"], transcript, db="d1")):
        for function, (name, feature) in api_names.items():
            if wanted(name, feature):
                function(run, target)
    chosen = [f for f, (name, feature) in ui_names.items() if wanted(name, feature)]
    if chosen and not state["web"]:
        sys.exit("This run was launched with --no-web: it cannot drive the ui legs.")
    if chosen:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            ui = legs_web.Browser(playwright, state["web"], run)
            base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
            ui.build_without_server = lambda folder: build_dashboard(run, folder, "", base, "build-no-server")
            for function in chosen:
                function(run, api, ui)
            ui.browser.close()
    voice_features = ("sarvam-voice-pipeline", translation, documents, "ask-her")
    if not names or any(n in voice_features or n.startswith("voice-") for n in names):
        # A single named leg can run alone. Full and feature runs exercise the complete suite.
        command = [sys.executable, str(SCRIPTS / "legs_voice.py"), "--run", str(run)]
        base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
        if len(names) == 1 and names[0].startswith("voice-"):
            command.extend(["--only", names[0]])
        with (run / "logs" / "voice.log").open("a") as log:
            code = subprocess.run(command, env=base, stderr=log, timeout=420).returncode
        ledger(run, "drive", "legs_voice.py", code, "ok" if code == 0 else "fail", "logs/voice.log")
        if code != 0:
            with leg(run, "voice-harness", "sarvam-voice-pipeline", [], []) as record:
                record.check("voice legs ran", False, f"exit {code}; see logs/voice.log")
    legs = read_json(run / "results.json", {"legs": {}})["legs"]
    return bool(legs) and all(entry["status"] == "pass" for entry in legs.values())


def restore() -> bool:
    run = current()
    state = read_json(run / "run.json")
    answers = {}
    try:
        for name in ("api", "api_d1"):
            answers[name] = httpx.post(f"{state[name]}/__verify__/restore", timeout=60).json()
    except httpx.HTTPError as error:
        ledger(run, "restore", "POST /__verify__/restore", 1, "fail", type(error).__name__)
        return False
    baseline = {"system_controls": 1, "user_credentials": 1, "users": 1}
    expected = {"tables": baseline, "dials": 0, "timers": 0}
    clean = all(answer["after"] == expected for answer in answers.values())
    evidence = read_json(run / "evidence-post-restore.json", {})
    evidence["data"] = {
        "restored_at": now(), "databases": answers, "clean": clean,
        "note": "What remains is the harness's own account. The database files are removed at cleanup.",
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
    scratch = Path(state["scratch"])
    if scratch.name.startswith("namasteparent-verify-"):
        shutil.rmtree(scratch, ignore_errors=True)
    evidence = read_json(run / "evidence-post-restore.json", {})
    evidence["processes"] = {
        "checked_at": now(), "stopped": stopped, "ports_free": ports,
        "local_env_files_unchanged": fingerprint() == state["env_files"],
        "scratch_removed": not scratch.exists(),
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
              "- No real Sarvam or Piopiy service was contacted, and no phone rang.",
              ("- A real Cloudflare D1 database was used for the `@d1` legs." if state["live_d1"]
               else "- Cloudflare D1 and Pages were not contacted: their stand-ins do not prove the real ones."),
              "- Silero voice detection, real audio and the Gemini Live conversation are not exercised.",
              "- The webhook check is a shared secret header, not a signature over the body."]
    if state["ports"] != state["preferred_ports"]:
        ports = lambda p: ", ".join(f"{name} {port}" for name, port in p.items())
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


def everything(web: bool = True, live_d1: bool = False) -> bool:
    if not launch(web, live_d1):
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
    parser.add_argument("--no-web", action="store_true", help="backends only, for api and voice legs")
    parser.add_argument("--live-d1", action="store_true",
                        help="run the @d1 legs on a real, empty D1 database (VERIFY_D1_* variables)")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # keep order with the voice legs' output
    web = not args.no_web
    actions = {"run": lambda: everything(web, args.live_d1),
               "launch": lambda: launch(web, args.live_d1), "doctor": doctor, "restore": restore,
               "cleanup": cleanup, "report": report, "drive": lambda: drive(args.names)}
    sys.exit(0 if actions[args.command]() else 1)


if __name__ == "__main__":
    main()
