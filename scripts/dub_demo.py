#!/usr/bin/env python3
"""Dub the landing page's 22 seconds with Sarvam Content Studio. Opt-in: about ₹28 for two languages.

    backend/.venv/bin/python scripts/dub_demo.py                          # Hindi and English
    backend/.venv/bin/python scripts/dub_demo.py --languages ta-IN bn-IN  # any others, later

Run on a Mac, which has `afconvert`. It uses SARVAM_API_KEY from the environment or .env, prints the
price and sends nothing until you type yes.

It takes one input, which it cannot be told otherwise: the demo's own clip, checked by its checksum.
Both people in it are synthetic voices. A job with more than one speaker is always cloned, so Asha's
turns and the parent's go as two jobs of one speaker each, in two of Sarvam's ready-made voices.
The pieces that come back are put where the originals were, so the pause before the parent admits it
stays. Only `ishita` is named as a voice in Sarvam's documentation: if the other is refused, nothing
has been billed, and `--parent-voice` names another.

Writes `frontend/public/demo/basanti-1-moment.<language>.m4a` and lists it in `dubs.json`, which is
what makes the demo offer it. Then run `npm test`, and take out of the README that no dub has been made.
"""

import argparse
import array
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "scripts"))
os.environ.setdefault("CRON_SECRET", "unused-by-this-script")  # the settings insist on one

import rebuild_demo  # noqa: E402  the demo's data, and who speaks when in the clip

from app import languages  # noqa: E402
from app.services import dubbing  # noqa: E402
from config import settings  # noqa: E402

RATE = 24_000  # samples a second, mono, everywhere below
GAP = 0.8  # digital silence between two turns in one speaker's file, and where the dub is cut again
PAD = 0.15  # taken with each turn, so that no first or last sound is clipped
SPILL = 2.0  # how far past the clip's end a dubbed last word may run
QUIET = 400  # a sample this small is not speech


class Overlapping(ValueError):
    """A dubbed turn would be heard over the next speaker's."""


def _samples(seconds: float) -> int:
    return round(seconds * RATE)


def _afconvert(*args: str) -> None:
    if not shutil.which("afconvert"):
        sys.exit("This script needs `afconvert`, which comes with macOS.")
    subprocess.run(["afconvert", *args], check=True, capture_output=True)


def decode(sound: bytes, suffix: str) -> array.array:
    """Any sound file as mono samples at one rate."""
    with tempfile.TemporaryDirectory() as scratch:
        source, plain = Path(scratch) / f"in{suffix}", Path(scratch) / "plain.wav"
        source.write_bytes(sound)
        _afconvert("-f", "WAVE", "-d", f"LEI16@{RATE}", "-c", "1", str(source), str(plain))
        with wave.open(str(plain), "rb") as opened:
            return array.array("h", opened.readframes(opened.getnframes()))


def wav(samples: array.array, path: Path) -> None:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(samples.tobytes())


def encode(samples: array.array, path: Path) -> None:
    with tempfile.TemporaryDirectory() as scratch:
        plain = Path(scratch) / "plain.wav"
        wav(samples, plain)
        _afconvert("-f", "m4af", "-d", "aac", "-b", "48000", str(plain), str(path))


def the_clip() -> tuple[bytes, dict, list[dict], str]:
    """The demo's own clip, its turns and its language, or nothing."""
    moment = json.loads(rebuild_demo.MOMENT.read_text(encoding="utf-8"))
    data = json.loads(rebuild_demo.DATA.read_text(encoding="utf-8"))
    sound = (rebuild_demo.SOUNDS / f"{moment['call']}-moment.m4a").read_bytes()
    if sha256(sound).hexdigest() != moment["sha256"]:
        sys.exit("The clip is not the one the demo plays. Nothing was sent.")
    person = next(p for p in data["people"] if any(c["key"] == moment["call"] for c in p["calls"]))
    return sound, moment, rebuild_demo.clip_turns(data, moment), languages.with_or_in(person["language"])


@dataclass(frozen=True)
class Place:
    """One turn inside a speaker's file, and where in the clip it came from. In samples."""

    from_: int
    to: int
    at: int
    turn: dict


def one_speaker(clip: array.array, turns: list[dict], asha: bool) -> tuple[array.array, list[Place]]:
    """One speaker's turns, one after another with silence between."""
    file, places = array.array("h"), []
    for turn in (t for t in turns if t["asha"] == asha):
        start, end = max(_samples(turn["start"] - PAD), 0), min(_samples(turn["end"] + PAD), len(clip))
        if file:
            file.extend([0] * _samples(GAP))
        places.append(Place(len(file), len(file) + end - start, start, turn))
        file.extend(clip[start:end])
    return file, places


def _cuts(places: list[Place], length: int) -> list[tuple[int, int, Place]]:
    """Where a dubbed file is cut into its turns again: in the middle of each silence."""
    edges = [0, *(place.to + _samples(GAP) // 2 for place in places[:-1]), length]
    return list(zip(edges, edges[1:], places))


def put_back(dubbed: dict[bool, array.array], places: dict[bool, list[Place]], turns: list[dict], length: int) -> array.array:
    """Both speakers' dubbed turns, each where its original was, on the clip's clock."""
    track = array.array("h", bytes(2 * (length + _samples(SPILL))))
    last = 0
    for asha, file in dubbed.items():
        for start, end, place in _cuts(places[asha], len(file)):
            piece, at = file[start:end], place.at - (place.from_ - start)
            heard = [i for i, value in enumerate(piece) if abs(value) > QUIET]
            if not heard:
                raise Overlapping("a turn came back silent")
            first, final = at + heard[0], at + heard[-1] + 1
            before = max((_samples(t["end"]) for t in turns if t["end"] <= place.turn["start"]), default=0)
            after = min((_samples(t["start"]) for t in turns if t["start"] >= place.turn["end"]), default=len(track))
            if first < before or final > after:
                raise Overlapping("a turn would be heard over the next one")
            last = max(last, final)
            for i, value in enumerate(piece):  # all of it: a word passes through samples that are nearly nothing
                if value and 0 <= at + i < len(track):
                    track[at + i] = max(-32768, min(32767, track[at + i] + value))
    return track[: max(length, last)]


_CUE = re.compile(
    r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{1,3})[^\n]*\n(.*?)(?:\n\s*\n|\Z)",
    re.DOTALL,
)


def subtitles(srt: str) -> list[tuple[float, float, str]]:
    def seconds(hours, minutes, whole, part):
        return int(hours) * 3600 + int(minutes) * 60 + int(whole) + int(part.ljust(3, "0")) / 1000

    return [
        (seconds(*found[:4]), seconds(*found[4:8]), " ".join(found[8].split()))
        for found in _CUE.findall(srt.replace("\r\n", "\n"))
    ]


def moved(cues: list, places: list[Place], length: int, asha: bool) -> list[dict]:
    """A job's subtitles, moved from its own file's clock to the clip's."""
    lines = []
    cuts = _cuts(places, length)
    for start, end, text in cues:
        middle = _samples((start + end) / 2)
        for cut_from, cut_to, place in cuts:
            if cut_from <= middle < cut_to and text:
                shift = (place.at - place.from_) / RATE
                lines.append({"asha": asha, "start": round(max(start + shift, 0), 2),
                              "end": round(end + shift, 2), "text": text})
                break
    return lines


async def dub(wanted: list[str], voices: dict[bool, str], out: Path, every: float, within: float) -> bool:
    """Both jobs, and a file for each language that came back whole. False if any did not."""
    sound, moment, turns, source = the_clip()
    clip = decode(sound, ".m4a")
    files, places = {}, {}
    for asha in voices:
        files[asha], places[asha] = one_speaker(clip, turns, asha)
    async with httpx.AsyncClient(timeout=dubbing.TIMEOUT_SECONDS) as client:
        # Both are made before either is uploaded: a refused voice then costs nothing.
        jobs = {
            asha: await dubbing.create(client, source, wanted, voice, "demo-asha" if asha else "demo-parent")
            for asha, voice in voices.items()
        }
        with tempfile.TemporaryDirectory() as scratch:
            for asha, job in jobs.items():
                path = Path(scratch) / "turns.wav"
                wav(files[asha], path)
                await dubbing.upload(client, job, path.read_bytes())
        for job in jobs.values():
            await dubbing.start(client, job)
        print("Both jobs are running. This takes a few minutes.")
        ready = {asha: await dubbing.finished(client, job, wanted, every, within) for asha, job in jobs.items()}

        manifest = out / rebuild_demo.DUBS.name
        data = json.loads(rebuild_demo.DATA.read_text(encoding="utf-8"))
        saved = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
        saved = json.loads(rebuild_demo.dubs(data, saved))
        kept = Path(tempfile.mkdtemp(prefix="namasteparent-dub-"))  # outside the repository
        print(f"Sarvam's own files are kept in {kept}")
        whole = True
        for language in wanted:
            if any((language, kind) not in ready[asha] for asha in voices for kind in dubbing.EXPORTS):
                print(f"{language}: not dubbed for both speakers. Nothing was saved for it.")
                whole = False
                continue
            dubbed, lines = {}, []
            for asha in voices:
                got = {kind: await dubbing.fetch(client, ready[asha][language, kind]) for kind in dubbing.EXPORTS}
                speaker = "asha" if asha else "parent"
                for kind, content in got.items():
                    (kept / f"{language}-{speaker}.{'wav' if kind == 'audio' else kind}").write_bytes(content)
                dubbed[asha] = decode(got["audio"], ".wav")
                lines += moved(subtitles(got["srt"].decode("utf-8-sig")), places[asha], len(dubbed[asha]), asha)
            try:
                track = put_back(dubbed, places, turns, len(clip))
            except Overlapping as e:
                print(f"{language}: {e}. Nothing was saved for it.")
                whole = False
                continue
            name = f"{moment['call']}-moment.{language}.m4a"
            encode(track, out / name)
            saved["dubs"][language] = {
                "file": name,
                "sha256": sha256((out / name).read_bytes()).hexdigest(),
                "on": date.today().isoformat(),
                "voices": {"asha": voices[True], "parent": voices[False]},
                "lines": sorted(lines, key=lambda line: line["start"]),
            }
            manifest.write_text(json.dumps(saved, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(f"{language}: saved {name}")
    return whole


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--languages", nargs="+", default=["hi-IN", "en-IN"], choices=dubbing.TARGETS)
    parser.add_argument("--asha-voice", default="ishita", help="Asha's ready-made voice")
    parser.add_argument("--parent-voice", default="ritu", help="the parent's, which must be another one")
    parser.add_argument("--out", type=Path, default=rebuild_demo.SOUNDS, help="folder for the sound and dubs.json")
    parser.add_argument("--every", type=float, default=15.0, help="seconds between two looks at a job")
    args = parser.parse_args(argv)
    if not settings.SARVAM_API_KEY:
        sys.exit("Set SARVAM_API_KEY in the environment or .env first.")
    if args.asha_voice == args.parent_voice:
        sys.exit("The two speakers need two voices.")
    wanted = list(dict.fromkeys(args.languages))
    sound, _, turns, _ = the_clip()
    lengths = [
        sum(t["end"] - t["start"] + 2 * PAD for t in turns if t["asha"] == asha)
        + GAP * (sum(t["asha"] == asha for t in turns) - 1)
        for asha in (True, False)
    ]
    print(
        f"This dubs {sum(lengths):.0f} seconds of the demo's own clip into {len(wanted)} language(s), as two "
        f"jobs: about ₹{dubbing.rupees(lengths, len(wanted)):.0f} of your Sarvam credits, before tax."
    )
    if input("Type yes to spend them: ").strip().lower() != "yes":
        print("Nothing was sent.")
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    voices = {True: args.asha_voice, False: args.parent_voice}
    try:
        return 0 if asyncio.run(dub(wanted, voices, args.out, args.every, within=900)) else 1
    except dubbing.DubbingFailed as e:
        print(f"Stopped: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
