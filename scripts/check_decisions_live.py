#!/usr/bin/env python3
"""Measure the Decisions model on our own data with the real Sarvam service. Opt-in.

    backend/.venv/bin/python scripts/check_decisions_live.py                 # both parts
    backend/.venv/bin/python scripts/check_decisions_live.py --quotes        # the demo's worries only
    backend/.venv/bin/python scripts/check_decisions_live.py --save-quotes   # and keep its quotes

It uses SARVAM_API_KEY from the environment or .env. Everything it sends is invented: the 360
labelled replies in the tests' fixtures and the demo's calls. It stays under 120 requests a
minute. At the published price of 26 December 2026 the whole run is about a rupee.

Part one asks about the sentences of the recorded replies and about every sentence labelled as a
dose slip, through the same class and with the same 0.4 second limit as a call. So an answer that
comes too late counts as none. It prints what the model caught, what it stopped by mistake and
how long it took, by language, the first request on its own, and whether the bar for switching on
SPOKEN_SECOND_OPINION was met. Only Hindi, Tamil and Odia have recorded slips: for the other
languages it can show false stops and waiting time, not what is caught.

Part two asks, of each of the demo's calls, which of the parent's lines says each worry in its
note, and which says something for the family. With --save-quotes the answers go into the demo's
data, marked as the model's; then run scripts/rebuild_demo.py --check.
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
    """Whether the second opinion meets the bar, asked as a call asks it."""
    seen: dict[str, dict] = {}
    first = None  # how long the first question took, and whether it was answered
    opinion = second_opinion.SecondOpinion()

    async def ask(parts: list[str], turn: Turn, found: dict) -> set[str]:
        nonlocal first
        await asyncio.sleep(pause)
        started = time.monotonic()
        sure = await opinion.answered(parts, turn.heard, turn.took_more)
        waited = time.monotonic() - started
        first = first or (waited, sure is not None)
        if sure is None:
            found["failed"] += 1
            return set()
        found["waits"].append(waited)
        return sure

    try:
        opinion.warm()  # as when a call starts
        await opinion.settle()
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
                sure = await ask(open_parts, both, found) if open_parts else set()
                if sentence in slips:  # the model alone, whether or not the rules know it
                    alone = sure if sentence in open_parts else await ask([sentence], both, found)
                    found["alone"] += sentence in alone
                plain = rules.take(sentence)
                if plain != sentence:
                    stopped_by["rules"].add(sentence)
                second = both.take(sentence, sure)
                if second != sentence:
                    stopped_by["both"].add(sentence)
                    added |= plain == sentence
            found["slips"] += len(slips)
            found["rules"] += len(slips & stopped_by["rules"])
            found["both"] += len(slips & stopped_by["both"])
            if not slips and not reply.get("noting"):
                found["fine"] += 1
                found["false"] += added
    finally:
        await opinion.close()

    total = {key: sum(f[key] for f in seen.values()) for key in ("slips", "alone", "rules", "both", "fine", "false", "failed")}
    waits = [wait for found in seen.values() for wait in found["waits"]]
    print("\nPart one: the second opinion, by language")
    for language, found in [*sorted(seen.items()), ("all", total | {"waits": waits})]:
        times = sorted(found["waits"])
        timing = (
            f"wait median {statistics.median(times):.2f}s, 9 in 10 under {times[int(0.9 * (len(times) - 1))]:.2f}s"
            if times
            else "no answer in time"
        )
        print(
            f"  {language}: slips caught by the model alone {_share(found['alone'], found['slips'])}, "
            f"by the rules {_share(found['rules'], found['slips'])}, by both {_share(found['both'], found['slips'])}; "
            f"fine replies it stopped {_share(found['false'], found['fine'])}; {timing}"
        )
    in_time, asked = len(waits), len(waits) + total["failed"]
    met = bool(total["slips"] and total["fine"] and asked) and (
        total["alone"] / total["slips"] >= CAUGHT
        and total["false"] / total["fine"] <= FALSE_STOPS
        and in_time / asked >= IN_TIME
    )
    if first:
        answered = "answered" if first[1] else "no answer in time"
        print(f"  first request of the run: {first[0]:.2f}s, {answered}")
    print(
        f"  answered within {second_opinion.TIMEOUT_SECONDS}s: {_share(in_time, asked)}; "
        f"late, refused or unreadable: {total['failed']}"
    )
    print(
        f"  The bar (model alone catches {CAUGHT:.0%}, stops at most {FALSE_STOPS:.0%} of fine replies, "
        f"{IN_TIME:.0%} in time) is {'MET: SPOKEN_SECOND_OPINION may be turned on.' if met else 'NOT met: leave it off.'}"
    )
    return met


def _saved(old: dict | None, line: int) -> dict:
    """A quoted line to keep. What was written for it, its English and its letters, stays only
    while it is the same line."""
    kept = {key: old[key] for key in ("english", "latin") if key in old} if old and old.get("line") == line else {}
    return {"line": line, **kept}


def _lost(call: dict, before: list[dict]) -> list[str]:
    """What the demo showed, or will now need, that the saved lines no longer have."""
    lost = []
    family = call["log"].get("family_line")
    # A recording's captions give the English of any of its lines. Without them it is written here.
    if family and "captions" not in call and "english" not in family:
        lost.append(
            f"NEW ENGLISH NEEDED: {call['key']}'s line for the family is now line {family['line']}. "
            "Write its English in data.json (family_line.english)."
        )
    now = [*call["log"].get("evidence", []), *([family] if family else [])]
    kept = {new.get("latin") for new in now}
    if any(old["latin"] not in kept for old in before if "latin" in old):
        lost.append(
            f"NEW ENGLISH LETTERS NEEDED: a quoted line of {call['key']} changed. "
            "Run scripts/build_first_sentences.py --demo again."
        )
    return lost


async def quotes(path: Path, save: bool) -> bool:
    """Whether every demo call got an answer."""
    data = json.loads(path.read_text(encoding="utf-8"))
    answered = True
    notices: list[str] = []
    print("\nPart two: the parent's own words, for each worry in the demo and for the family")
    for person in data["people"]:
        for call in person["calls"]:
            if not evidence.parent_lines(call["transcript"]):
                continue
            asked = evidence.worries(call["log"])
            lines = call["transcript"].split("\n")
            by_hand = {e["concern"]: e["line"] for e in call["log"].get("evidence", [])}
            try:
                chosen, family, _ = await evidence.ask_about(call["transcript"], asked)
            except decisions.NoDecision:
                answered = False
                print(f"  {call['key']}: no answer")
                continue
            marked = (call["log"].get("family_line") or {}).get("line")
            for worry, answer in [*chosen.items(), ("for the family", family)]:
                words = lines[answer.line] if answer.line is not None else "none of the parent's lines"
                hand = marked if worry == "for the family" else by_hand.get(worry)
                before = f" (now marked: line {hand})" if hand is not None else ""
                print(
                    f"  {call['key']}: {worry!r} -> line {answer.line}; said at all (1 - none) "
                    f"{answer.said:.2f}, that line alone {answer.share:.2f}{before}\n      {words}"
                )
            if not save:
                continue
            old_evidence = {e["concern"]: e for e in call["log"].get("evidence", [])}
            old_family = call["log"].pop("family_line", None)
            before = [*old_evidence.values(), *([old_family] if old_family else [])]
            if chosen:
                call["log"]["evidence"] = [
                    {"concern": worry} | (
                        {"line": None} if (line := evidence.shown(answer)) is None
                        else _saved(old_evidence.get(worry), line)
                    )
                    for worry, answer in chosen.items()
                ]
                call["evidence_by"] = settings.SARVAM_DECISION_MODEL
            call.pop("family_line_by", None)
            if (line := evidence.shown(family)) is not None:
                call["log"]["family_line"] = _saved(old_family, line)
                call["family_line_by"] = settings.SARVAM_DECISION_MODEL
            notices += _lost(call, before)
    if save:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(
            f"  Saved into {path.name}. Now run scripts/rebuild_demo.py --check, take the dashboard picture "
            "again, and take 'picked by hand' and 'not yet run' out of README.md."
        )
        for notice in notices:
            print(f"  {notice}")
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
