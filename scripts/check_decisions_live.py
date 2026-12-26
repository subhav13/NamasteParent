#!/usr/bin/env python3
"""Measure the Decisions model on our own data with the real Sarvam service. Opt-in.

    backend/.venv/bin/python scripts/check_decisions_live.py                 # both parts
    backend/.venv/bin/python scripts/check_decisions_live.py --quotes        # the demo's worries only
    backend/.venv/bin/python scripts/check_decisions_live.py --save-quotes   # and keep its quotes

It uses SARVAM_API_KEY from the environment or .env. Everything it sends is invented: the 360
labelled replies in the tests' fixtures and the demo's calls. It stays under 120 requests a
minute. At the published price of 26 December 2026 the whole run is about a rupee.

Part one asks about the sentences of the recorded replies, as the second opinion would during a
call, and about every sentence labelled as a dose slip. It prints what the model caught, what it
stopped by mistake and how long it took, by language, and whether the bar for switching on
SPOKEN_SECOND_OPINION was met. Only Hindi, Tamil and Odia have recorded slips: for the other
languages it can show false stops and waiting time, not what is caught.

Part two asks which of the parent's lines says each worry in the demo's notes. With
--save-quotes the answers go into the demo's data, marked as the model's; then run
scripts/rebuild_demo.py --check.
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
os.environ.setdefault("CRON_SECRET", "unused-by-this-script")  # the settings insist on one

import app.voice  # noqa: E402, F401  (switches the voice library's telemetry off first)

from app.services import decisions, evidence  # noqa: E402
from app.voice import second_opinion  # noqa: E402
from app.voice.sarvam_services import SentenceAggregator  # noqa: E402
from app.voice.spoken_guard import Turn  # noqa: E402
from config import settings  # noqa: E402

REPLIES = REPO / "backend" / "tests" / "fixtures" / "spoken_replies.json"
DEMO = REPO / "frontend" / "src" / "lib" / "demo" / "data.json"
MEASURING_TIMEOUT = 5  # long enough to see how late a late answer is
PAUSE_SECONDS = 0.55  # 120 requests a minute
# The bar for switching the second opinion on.
CAUGHT, FALSE_STOPS, IN_TIME = 0.90, 0.02, 0.90


async def sentences(text: str) -> list[str]:
    splitter = SentenceAggregator()
    parts = [aggregation.text async for aggregation in splitter.aggregate(text)]
    if rest := await splitter.flush():
        parts.append(rest.text)
    return [part.strip() for part in parts if part.strip()]


def _share(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "none to measure"


async def guard(replies: list[dict], pause: float) -> bool:
    """Whether the second opinion meets the bar."""
    seen: dict[str, dict] = {}
    async with second_opinion.new_client() as client:
        for reply in replies:
            found = seen.setdefault(
                reply["lang"],
                {"slips": 0, "alone": 0, "rules": 0, "both": 0, "fine": 0, "false": 0,
                 "waits": [], "failed": 0},
            )  # fmt: skip
            rules, both = Turn(reply["lang"], reply.get("heard")), Turn(reply["lang"], reply.get("heard"))
            slips, stopped_by = set(reply.get("slip", [])), {"rules": set(), "both": set()}
            added = False
            for sentence in await sentences(reply["text"]):
                open_parts = both.doubtful(sentence)
                asked = list(dict.fromkeys([*open_parts, *([sentence] if sentence in slips else [])]))
                sure = set()
                for part in asked:
                    await asyncio.sleep(pause)
                    started = time.monotonic()
                    try:
                        answer = await decisions.ask(
                            client,
                            second_opinion.state(reply.get("heard")),
                            {"sentence": second_opinion.question(part)},
                            timeout=MEASURING_TIMEOUT,
                        )
                    except decisions.NoDecision:
                        found["failed"] += 1
                        continue
                    found["waits"].append(time.monotonic() - started)
                    if answer["sentence"].noul >= second_opinion.SURE:
                        sure.add(part)
                found["alone"] += sentence in slips and sentence in sure
                plain = rules.take(sentence)
                if plain != sentence:
                    stopped_by["rules"].add(sentence)
                second = both.take(sentence, sure & set(open_parts))
                if second != sentence:
                    stopped_by["both"].add(sentence)
                    added |= plain == sentence
            found["slips"] += len(slips)
            found["rules"] += len(slips & stopped_by["rules"])
            found["both"] += len(slips & stopped_by["both"])
            if not slips and not reply.get("noting"):
                found["fine"] += 1
                found["false"] += added

    total = {key: sum(f[key] for f in seen.values()) for key in ("slips", "alone", "rules", "both", "fine", "false", "failed")}
    waits = [wait for found in seen.values() for wait in found["waits"]]
    print("\nPart one: the second opinion, by language")
    for language, found in [*sorted(seen.items()), ("all", total | {"waits": waits})]:
        times = sorted(found["waits"])
        timing = (
            f"wait median {statistics.median(times):.2f}s, 9 in 10 under {times[int(0.9 * (len(times) - 1))]:.2f}s"
            if times
            else "no answer"
        )
        print(
            f"  {language}: slips caught by the model alone {_share(found['alone'], found['slips'])}, "
            f"by the rules {_share(found['rules'], found['slips'])}, by both {_share(found['both'], found['slips'])}; "
            f"fine replies it stopped {_share(found['false'], found['fine'])}; {timing}"
        )
    in_time = sum(wait <= second_opinion.TIMEOUT_SECONDS for wait in waits)
    asked = len(waits) + total["failed"]
    met = bool(total["slips"] and total["fine"] and asked) and (
        total["alone"] / total["slips"] >= CAUGHT
        and total["false"] / total["fine"] <= FALSE_STOPS
        and in_time / asked >= IN_TIME
    )
    print(f"  answered within {second_opinion.TIMEOUT_SECONDS}s: {_share(in_time, asked)}; no answer: {total['failed']}")
    print(
        f"  The bar (model alone catches {CAUGHT:.0%}, stops at most {FALSE_STOPS:.0%} of fine replies, "
        f"{IN_TIME:.0%} in time) is {'MET: SPOKEN_SECOND_OPINION may be turned on.' if met else 'NOT met: leave it off.'}"
    )
    return met


async def quotes(path: Path, save: bool) -> bool:
    """Whether every demo note got an answer."""
    data = json.loads(path.read_text(encoding="utf-8"))
    answered = True
    print("\nPart two: the parent's words behind each worry in the demo")
    for person in data["people"]:
        for call in person["calls"]:
            asked = evidence.worries(call["log"])
            if not asked:
                continue
            lines = call["transcript"].split("\n")
            by_hand = {e["concern"]: e["line"] for e in call["log"].get("evidence", [])}
            try:
                chosen = await evidence.ask_about(call["transcript"], asked)
            except decisions.NoDecision:
                answered = False
                print(f"  {call['key']}: no answer")
                continue
            for worry, (line, probability) in chosen.items():
                words = lines[line] if line is not None else "none of the parent's lines"
                before = f" (now marked: line {by_hand[worry]})" if worry in by_hand else ""
                print(f"  {call['key']}: {worry!r} -> line {line}, sure {probability:.2f}{before}\n      {words}")
            if save:
                call["log"]["evidence"] = [
                    {"concern": worry, "line": line if probability >= evidence.SURE else None}
                    for worry, (line, probability) in chosen.items()
                ]
                call["evidence_by"] = settings.SARVAM_DECISION_MODEL
    if save:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(
            f"  Saved into {path.name}. Now run scripts/rebuild_demo.py --check, take the dashboard picture "
            "again, and take 'picked by hand' and 'not yet run' out of README.md."
        )
    return answered


async def main(arguments: argparse.Namespace) -> int:
    if not decisions.is_set_up():
        print("SARVAM_API_KEY is not set, in the environment or .env.", file=sys.stderr)
        return 2
    ok = True
    if not arguments.quotes:
        replies = json.loads(REPLIES.read_text(encoding="utf-8"))["replies"]
        ok = await guard(replies, PAUSE_SECONDS)
    return 0 if await quotes(DEMO, arguments.save_quotes) and ok else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--quotes", action="store_true", help="only the demo's worries")
    parser.add_argument("--save-quotes", action="store_true", help="write its quotes into the demo's data")
    sys.exit(asyncio.run(main(parser.parse_args())))
