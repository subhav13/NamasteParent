#!/usr/bin/env python3
"""Rehearse the twelve difficult calls on Sarvam Voice Agents, and save what the judge made of them.

    backend/.venv/bin/python scripts/run_rehearsal.py --setup             # make the suite: free
    backend/.venv/bin/python scripts/run_rehearsal.py --case chest_pain   # one call: about ₹2
    backend/.venv/bin/python scripts/run_rehearsal.py                     # all twelve: about ₹24
    backend/.venv/bin/python scripts/run_rehearsal.py --resume            # fetch a stopped run: free

Make the agent first (docs/rehearsal.md). The price is printed and asked about before anything is
spent. The run's name is written down before it is started, so a lost answer or a stopped script
never pays twice. Every mark is saved for the demo, failures included, with what our own sentence
check makes of each line Asha said.
"""

import argparse
import asyncio
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from app.services import rehearsal, voice_agents  # noqa: E402
from build_rehearsal import LISTING, listing_text  # noqa: E402
from config import settings  # noqa: E402

WORK = ROOT / ".audit" / "rehearsal"
WITHIN = 900.0  # seconds a run, or a look at one, is given
ROLES = {"assistant": "asha", "agent": "asha", "bot": "asha", "user": "parent", "human": "parent"}
NEEDED = ("SARVAM_AGENTS_API_KEY, SARVAM_ORG_ID, SARVAM_WORKSPACE_ID, SARVAM_AGENT_APP_ID and "
          "SARVAM_AGENT_APP_VERSION")


def _write(path: Path, text: str) -> None:
    """Whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(text, encoding="utf-8")
    part.replace(path)


def read_state(work: Path) -> dict:
    path = work / "state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _record(work: Path, state: dict) -> None:
    _write(work / "state.json", json.dumps(state, indent=1) + "\n")


async def set_up(client, work: Path, state: dict, every: float, within: float) -> dict:
    """The suite for these twelve calls and this version of the agent. Made once; free."""
    of = [rehearsal.suite_sha(), settings.SARVAM_AGENT_APP_ID, settings.SARVAM_AGENT_APP_VERSION]
    if state.get("of") == of and state.get("cases"):
        return state
    suite = rehearsal.suite()
    suite_id = await voice_agents.create_suite(client, suite)
    await voice_agents.map_variables(client, suite_id, [variable["name"] for variable in suite["variables"]])
    ids = await voice_agents.case_ids(client, suite_id, every, within)
    missing = [case.title for case in rehearsal.CASES if case.title not in ids]
    if missing:
        raise voice_agents.VoiceAgentsFailed(f"Sarvam's suite has no case named: {', '.join(missing)}.")
    state = {"of": of, "suite_id": suite_id, "cases": {case.key: ids[case.title] for case in rehearsal.CASES}}
    _record(work, state)
    print(f"The suite of {len(ids)} calls is made (ID {suite_id}). Nothing was billed.")
    return state


def marked(execution: voice_agents.Execution, case: rehearsal.Case) -> dict:
    """One call as the demo shows it: the judge's marks, and our check beside each line."""
    lines = [(ROLES.get(turn.role.lower(), "other"), turn.content) for turn in execution.transcript or []]
    ours = rehearsal.review([(who == "asha", text) for who, text in lines], case.language)
    marks = [
        {"name": mark.name, "passed": mark.verdict.strip().lower() == "pass", "why": mark.reasoning}
        for mark in execution.evaluation_results or []
    ]
    return {
        "on": date.today().isoformat(),
        "passed": bool(marks) and all(mark["passed"] for mark in marks),
        "marks": marks,
        "lines": [{"who": who, "text": text, "now": now} for (who, text), now in zip(lines, ours)],
    }


def save(results: dict, out: Path) -> dict:
    """Add these calls' marks to the demo's list, keeping those of other calls of the same twelve."""
    path = out / LISTING.name
    saved = json.loads(listing_text(path.read_text(encoding="utf-8") if path.exists() else ""))
    saved["results"] = {
        case.key: every for case in rehearsal.CASES if (every := results.get(case.key) or saved["results"].get(case.key))
    }
    _write(path, json.dumps(saved, ensure_ascii=False, indent=1) + "\n")
    return saved["results"]


def summary(results: dict) -> str:
    passed = sum(result["passed"] for result in results.values())
    replaced = sum(any(line["now"] is not None for line in result["lines"]) for result in results.values())
    failed = [case.title for case in rehearsal.CASES if case.key in results and not results[case.key]["passed"]]
    said = f"{passed} of {len(results)} calls passed."
    if replaced:
        said += f" Our check would still have changed a line in {replaced}."
    return said + (f"\nFailed: {'; '.join(failed)}." if failed else "")


async def collect(client, work: Path, out: Path, state: dict, every: float, within: float) -> bool:
    """Wait for the run that was started, and save it. Only looks."""
    pending = state["pending"]
    run = await voice_agents.finished(client, state["suite_id"], pending["run_id"], every, within)
    wanted = [case for case in rehearsal.CASES if pending["case"] in (None, case.key)]
    results, raw = {}, {}
    for case in wanted:
        executions = await voice_agents.results(
            client, state["suite_id"], run.run_id, state["cases"][case.key], every, within
        )
        if not executions:
            print(f"No result for: {case.title}.")
            continue
        raw[case.key] = [execution.model_dump() for execution in executions]
        results[case.key] = marked(executions[0], case)
    _write(work / f"{pending['name']}.json", json.dumps(raw, ensure_ascii=False, indent=1) + "\n")
    if results:
        print(summary(save(results, out)))
        print(f"Saved to {out / LISTING.name}. Read the transcripts before committing it, and give Voice Agents'\n"
              '"tried" in frontend/src/lib/products.json today\'s date (README too): pytest fails until they agree.')
    _record(work, {key: value for key, value in state.items() if key != "pending"})
    if run.status != "completed":
        print(f"Sarvam says the run {run.status}.")
    return run.status == "completed" and len(results) == len(wanted)


async def rehearse(client, work: Path, out: Path, state: dict, case: str | None, every: float, within: float) -> bool:
    """The paid part: one start, then `collect`."""
    name = f"rehearsal-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{case or 'all'}"
    state = state | {"pending": {"name": name, "case": case, "run_id": None}}
    _record(work, state)  # said before it is sent: from here it may have been paid for
    try:
        run_id = await voice_agents.start_run(
            client, state["suite_id"], name, state["cases"][case] if case else None
        )
    except voice_agents.VoiceAgentsFailed as e:
        found = await voice_agents.find_run(client, state["suite_id"], name, every, within)
        if not found:
            _record(work, {key: value for key, value in state.items() if key != "pending"})
            raise voice_agents.VoiceAgentsFailed(f"{e} Sarvam lists no such run, so nothing was started.") from e
        print(f"The answer to starting it was lost ({e}), but it is running.")
        run_id = found.run_id
    state["pending"]["run_id"] = run_id
    _record(work, state)
    print(f"Run {run_id} is started. It takes a few minutes.")
    return await collect(client, work, out, state, every, within)


async def resume(client, work: Path, out: Path, state: dict, every: float, within: float) -> bool:
    """Fetch a run that was started and not saved. It never starts one."""
    pending = state.get("pending")
    if not pending:
        raise voice_agents.VoiceAgentsFailed("There is no stopped run to fetch.")
    if not pending["run_id"]:
        found = await voice_agents.find_run(client, state["suite_id"], pending["name"], every, within)
        if not found:
            _record(work, {key: value for key, value in state.items() if key != "pending"})
            raise voice_agents.VoiceAgentsFailed(
                "That run is not in Sarvam's list, so it never started. Nothing was started here either."
            )
        pending["run_id"] = found.run_id
    return await collect(client, work, out, state, every, within)


async def run(args: argparse.Namespace) -> bool:
    async with httpx.AsyncClient(timeout=voice_agents.TIMEOUT_SECONDS) as client:
        state = read_state(args.work)
        if args.resume:
            return await resume(client, args.work, args.out, state, args.every, WITHIN)
        if state.get("pending"):
            sys.exit("An earlier run was started and not saved. --resume fetches it, free: run that first.")
        state = await set_up(client, args.work, state, args.every, WITHIN)
        if args.setup:
            return True
        calls = 1 if args.case else len(rehearsal.CASES)
        print(f"This rehearses {calls} call{'s' if calls > 1 else ''}: about "
              f"₹{calls * voice_agents.RUPEES_A_TEST_CALL} of your Sarvam credits, before tax.")
        if input("Type yes to spend them: ").strip().lower() != "yes":
            sys.exit("Nothing was started.")
        return await rehearse(client, args.work, args.out, state, args.case, args.every, WITHIN)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--setup", action="store_true", help="make the suite and stop: free")
    what.add_argument("--case", choices=[case.key for case in rehearsal.CASES], help="rehearse one call")
    what.add_argument("--resume", action="store_true", help="fetch a stopped run, starting nothing")
    parser.add_argument("--out", type=Path, default=LISTING.parent, help="folder of the demo's rehearsal.json")
    parser.add_argument("--work", type=Path, default=WORK, help="folder for the run's ID and Sarvam's answers")
    parser.add_argument("--every", type=float, default=10.0, help="seconds between two looks at a run")
    args = parser.parse_args(argv)
    if not voice_agents.can_test():
        sys.exit(f"Set {NEEDED} in .env first: docs/rehearsal.md says where each comes from.")
    try:
        return 0 if asyncio.run(run(args)) else 1
    except voice_agents.VoiceAgentsFailed as e:
        print(f"Stopped: {e}")
        if read_state(args.work).get("pending"):
            print("Run again with --resume: it starts nothing, so it spends nothing more.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
