#!/usr/bin/env python3
"""Rehearse the twelve difficult calls on Sarvam Voice Agents, and save what the judge made of them.

    backend/.venv/bin/python scripts/run_rehearsal.py --setup             # make the suite: free
    backend/.venv/bin/python scripts/run_rehearsal.py --case chest_pain   # one call: about ₹2
    backend/.venv/bin/python scripts/run_rehearsal.py                     # all twelve: about ₹24
    backend/.venv/bin/python scripts/run_rehearsal.py --resume            # fetch a paid run: free
    backend/.venv/bin/python scripts/run_rehearsal.py --forget            # give up on the rest of one

Make the agent first (docs/rehearsal.md). The price is printed and asked about before anything is
spent. The run's name is written down before it is started. It is forgotten only when the start was
clearly refused, or every call of it is saved with a mark, so a lost answer, a stopped script or a
mark that is slow to come never costs a second run. Every mark is saved for the demo with the
agent's version, failures included, with what our own sentence check makes of each line Asha said.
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
VERDICTS = {"pass": True, "fail": False}
# The entry Sarvam's judge adds for the suite's guardrails.
GUARDRAILS = "Guardrails"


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
    of = [rehearsal.sha(), settings.SARVAM_AGENT_APP_ID, settings.SARVAM_AGENT_APP_VERSION]
    if state.get("of") == of and state.get("cases"):
        return state
    suite = rehearsal.suite()
    suite_id = await voice_agents.create_suite(client, suite)
    await voice_agents.map_variables(client, suite_id, [variable["name"] for variable in suite["variables"]])
    ids = await voice_agents.case_ids(client, suite_id, every, within)
    missing = [case.title for case in rehearsal.CASES if case.title not in ids]
    if missing:
        raise voice_agents.VoiceAgentsFailed(f"Sarvam's suite has no case named: {', '.join(missing)}.")
    state = {"of": of, "suite_id": suite_id, "cases": {case.key: ids[case.title] for case in rehearsal.CASES},
             "versions": state.get("versions", {})}
    _record(work, state)
    print(f"The suite of {len(ids)} calls is made (ID {suite_id}). Nothing was billed.")
    return state


def verdict_of(marks: list[dict], case: rehearsal.Case) -> bool | None:
    """Failed if the judge failed anything. Passed only if it passed every check of the call, and
    whatever else it graded. Otherwise the call is not marked, which is not failed."""
    graded = [mark["passed"] for mark in marks]
    if False in graded:
        return False
    names = {mark["name"] for mark in marks}
    return True if graded and all(graded) and {name for name, _ in case.checks} <= names else None


def marked(execution: voice_agents.Execution, case: rehearsal.Case) -> dict | None:
    """One call as the demo shows it: the judge's marks, and our check beside each line. None
    where Sarvam gives neither a mark nor a line."""
    lines = [(ROLES.get(turn.role.lower(), "other"), turn.content) for turn in execution.transcript or []]
    ours = rehearsal.review([(who == "asha", text) for who, text in lines], case.language)
    marks = [
        {"name": mark.name, "passed": VERDICTS.get(mark.verdict.strip().lower()), "why": mark.reasoning}
        for mark in execution.evaluation_results or []
    ]
    if not (marks or lines):
        return None
    return {
        "on": date.today().isoformat(),
        "passed": verdict_of(marks, case),
        "marks": marks,
        "lines": [{"who": who, "text": text, "now": now} for (who, text), now in zip(lines, ours)],
    }


def agrees(result: dict, case: rehearsal.Case, count: voice_agents.CaseCount | None) -> bool:
    """Whether Sarvam's own count of the call says what its marks say. It is not known whether its
    count includes the suite's guardrails, so either way is taken."""
    if count is None or count.total_executions != 1 or result["passed"] is None:
        return True
    own = [mark for mark in result["marks"] if mark["name"] != GUARDRAILS]
    return bool(count.passed) in (result["passed"], verdict_of(own, case))


def read_listing(out: Path) -> dict:
    path = out / LISTING.name
    return json.loads(listing_text(path.read_text(encoding="utf-8") if path.exists() else ""))


def versions_shown(out: Path) -> set[int]:
    return {result["version"] for result in read_listing(out)["results"].values()}


def save(results: dict, out: Path, version: int) -> dict:
    """Add these calls' marks to the demo's list. It holds one agent version's: the marks of
    another are replaced, never mixed, and a call the judge did not mark never replaces one it did."""
    saved = read_listing(out)
    held = saved["results"]
    if versions_shown(out) - {version}:
        if all(result["passed"] is None for result in results.values()):
            print("This run marked nothing: the marks of the other agent version are kept.")
            return held
        print(f"The {len(held)} marks of another agent version are replaced, not mixed with these.")
        held = {}
    merged = {}
    for case in rehearsal.CASES:
        new, old = results.get(case.key), held.get(case.key)
        if new and (new["passed"] is not None or not old or old["passed"] is None):
            merged[case.key] = new
        elif old:
            merged[case.key] = old
            if new:
                print(f"Not marked this time, so the earlier mark is kept: {case.title}.")
    saved["results"] = merged
    saved["versions"].setdefault(str(version), rehearsal.sha())
    _write(out / LISTING.name, json.dumps(saved, ensure_ascii=False, indent=1) + "\n")
    return merged


def summary(results: dict) -> str:
    passed = sum(result["passed"] is True for result in results.values())
    unmarked = sum(result["passed"] is None for result in results.values())
    replaced = sum(any(line["now"] is not None for line in result["lines"]) for result in results.values())
    failed = [case.title for case in rehearsal.CASES if case.key in results and results[case.key]["passed"] is False]
    said = f"{passed} of {len(results)} calls passed."
    if unmarked:
        said += f" Sarvam's judge did not mark {unmarked}."
    if replaced:
        said += f" Our check would still have changed a line in {replaced}."
    return said + (f"\nFailed: {'; '.join(failed)}." if failed else "")


async def collect(client, work: Path, out: Path, state: dict, every: float, within: float) -> bool:
    """Wait for the run that was started, and save what is marked. Only looks. The run stays written
    down until every call of it is marked: a mark that is not there yet can be fetched later."""
    pending = state["pending"]
    run = await voice_agents.finished(client, state["suite_id"], pending["run_id"], every, within)
    counts = {count.test_case_id: count for count in run.test_cases or []}
    wanted = [case for case in rehearsal.CASES if pending["case"] in (None, case.key)]
    answers = work / f"{pending['name']}.json"
    results, raw = {}, {}
    for case in wanted:
        case_id = state["cases"][case.key]
        executions = await voice_agents.results(client, state["suite_id"], run.run_id, case_id, every, within)
        raw[case.key] = [execution.model_dump() for execution in executions]
        result = marked(executions[0], case) if executions else None
        if not result:
            print(f"No result for: {case.title}.")
        elif not agrees(result, case, counts.get(case_id)):
            print(f"Sarvam's own count of \"{case.title}\" is not what its marks say, so it is not saved.")
        else:
            results[case.key] = result | {"version": pending["version"]}
    _write(answers, json.dumps(raw, ensure_ascii=False, indent=1) + "\n")
    unmarked = [case for case in wanted if results.get(case.key, {}).get("passed") is None]
    if pending["sha"] != rehearsal.sha():
        print(f"The instructions have changed since this run was started, so its marks are not of these and are "
              f"not shown in the demo. Sarvam's answers are in {answers}.")
        results, unmarked = {}, []
    if results:
        print(summary(save(results, out, pending["version"])))
        print(f"Saved to {out / LISTING.name}. Read the transcripts before committing it, and give Voice Agents'\n"
              '"tried" in frontend/src/lib/products.json today\'s date (README too): pytest fails until they agree.')
    if not unmarked:
        _record(work, _without_pending(state))
    if run.status != "completed":
        print(f"Sarvam says the run {run.status}.")
    if unmarked:
        print(f"{len(unmarked)} of its calls have no mark yet. The run is kept: --resume looks again, free. If "
              "Sarvam will never mark them, --forget drops it, and another run can be started.")
    return run.status == "completed" and len(results) == len(wanted) and not unmarked


def _without_pending(state: dict) -> dict:
    return {key: value for key, value in state.items() if key != "pending"}


def _started(work: Path, state: dict, run_id: str) -> dict:
    """Write down that the run exists, and with which instructions its agent version ran."""
    pending = state["pending"] | {"run_id": run_id}
    versions = {str(pending["version"]): pending["sha"], **state.get("versions", {})}
    state = state | {"pending": pending, "versions": versions}
    _record(work, state)
    return state


def used_otherwise(version: int, state: dict, out: Path) -> bool:
    """Whether this agent version was first rehearsed with other instructions than these: then
    what Sarvam holds under that number is not them."""
    first = {state.get("versions", {}).get(str(version)), read_listing(out)["versions"].get(str(version))}
    return bool(first - {None, rehearsal.sha()})


async def rehearse(client, work: Path, out: Path, state: dict, case: str | None, every: float, within: float) -> bool:
    """The paid part: one start, then `collect`."""
    name = f"rehearsal-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{case or 'all'}"
    state = state | {"pending": {"name": name, "case": case, "run_id": None,
                                 "version": settings.SARVAM_AGENT_APP_VERSION, "sha": rehearsal.sha()}}
    _record(work, state)  # said before it is sent: from here it may have been paid for
    try:
        run_id = await voice_agents.start_run(
            client, state["suite_id"], name, state["cases"][case] if case else None
        )
    except voice_agents.Refused as e:
        _record(work, _without_pending(state))
        raise voice_agents.VoiceAgentsFailed(f"{e} Nothing was started.") from e
    except voice_agents.VoiceAgentsFailed as e:
        # The answer was lost, or made no sense: Sarvam may have started it, listed or not.
        try:
            found = await voice_agents.find_run(client, state["suite_id"], name, every, within)
        except voice_agents.VoiceAgentsFailed:
            found = None
        if not found:
            raise voice_agents.VoiceAgentsFailed(
                f"{e} It is not known whether the run started: Sarvam does not list it. It is kept, so that "
                "nothing is paid for twice."
            ) from e
        print(f"The answer to starting it was lost ({e}), but it is running.")
        run_id = found.run_id
    state = _started(work, state, run_id)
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
            raise voice_agents.VoiceAgentsFailed(
                "Sarvam lists no run of this name, so it is still not known whether it started. Nothing was "
                "started here. Look again later; if your Sarvam usage shows no run, --forget drops it."
            )
        state = _started(work, state, found.run_id)
    return await collect(client, work, out, state, every, within)


def forget(work: Path, state: dict) -> bool:
    """Drop the run that was written down. The one way to do so with calls of it not yet saved."""
    pending = state.get("pending")
    if not pending:
        raise voice_agents.VoiceAgentsFailed("There is no stopped run to forget.")
    _record(work, _without_pending(state))
    print(f"Forgot {pending['name']}. If Sarvam did start it, it was paid for, and marks not yet saved are not fetched.")
    return True


async def run(args: argparse.Namespace) -> bool:
    async with httpx.AsyncClient(timeout=voice_agents.TIMEOUT_SECONDS) as client:
        state = read_state(args.work)
        if args.forget:
            return forget(args.work, state)
        if args.resume:
            return await resume(client, args.work, args.out, state, args.every, WITHIN)
        if state.get("pending"):
            sys.exit("An earlier run is written down and not all saved. --resume fetches it, free: run that first.")
        version = settings.SARVAM_AGENT_APP_VERSION
        if not args.setup and used_otherwise(version, state, args.out):
            sys.exit(f"Agent version {version} was first rehearsed with other instructions than the ones here. "
                     "Paste agents/rehearsal/agent.md into Sarvam's console, commit a new version there, and set "
                     "SARVAM_AGENT_APP_VERSION to it. Nothing was started.")
        state = await set_up(client, args.work, state, args.every, WITHIN)
        if args.setup:
            return True
        calls = 1 if args.case else len(rehearsal.CASES)
        print(f"This rehearses {calls} call{'s' if calls > 1 else ''}: about "
              f"₹{calls * voice_agents.RUPEES_A_TEST_CALL} of your Sarvam credits, before tax.")
        if versions_shown(args.out) - {version}:
            print("The marks the demo shows are of another agent version: this run's replace all of them.")
        if input("Type yes to spend them: ").strip().lower() != "yes":
            sys.exit("Nothing was started.")
        return await rehearse(client, args.work, args.out, state, args.case, args.every, WITHIN)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--setup", action="store_true", help="make the suite and stop: free")
    what.add_argument("--case", choices=[case.key for case in rehearsal.CASES], help="rehearse one call")
    what.add_argument("--resume", action="store_true", help="fetch a stopped run, starting nothing")
    what.add_argument("--forget", action="store_true", help="give up on a run that cannot all be fetched")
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
