#!/usr/bin/env python3
"""Dub the landing page's 22 seconds with Sarvam Content Studio. Opt-in: about ₹29 for two languages.

    backend/.venv/bin/python scripts/dub_demo.py                          # Hindi and English
    backend/.venv/bin/python scripts/dub_demo.py --languages ta-IN bn-IN  # any others, later

Run on a Mac, which has `afconvert`. It uses SARVAM_API_KEY from the environment or .env, prints the
price and sends nothing until you type yes.

If a run stops after the jobs have started, they are not lost: the job IDs are printed, and kept with
every downloaded file in `.audit/dub/`, which is not committed.

    backend/.venv/bin/python scripts/dub_demo.py --resume

finishes the newest such run. It creates and starts nothing, so it spends nothing.

It takes one input, which it cannot be told otherwise: the demo's own clip, checked by its checksum.
Both people in it are synthetic voices. A job with more than one speaker is always cloned, so Asha's
turns and the parent's go as two jobs of one speaker each, in two of Sarvam's ready-made voices.
The pieces that come back are put where the originals were, so the pause before the parent admits it
stays. Only `ishita` is named as a voice in Sarvam's documentation: if the other is refused, nothing
has been billed, and `--parent-voice` names another.

Writes `frontend/public/demo/basanti-1-moment.<language>.m4a` and lists it in `dubs.json`, which is
what makes the demo offer it. It ends by saying what else to change now that there is a dub.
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
GAP = 2.0  # digital silence between two turns in one speaker's file: room for a dubbed line to run long
SILENCE = 0.4  # a dub is cut into its turns again only in a silence at least this long
EARLY = 1.0  # how much sooner than in our file a dubbed line may begin
LATE = 2.0  # and how much later
STRADDLE = 0.25  # how far a subtitle's time may reach past a cut: they are not exact
PAD = 0.15  # taken with each turn, so that no first or last sound is clipped
SPILL = 2.0  # how far past the clip's end a dubbed last word may run
QUIET = 400  # a sample this small is not speech
WITHIN = 900.0  # seconds a job, a look or a download is given before the run stops
WORK = REPO / ".audit" / "dub"  # job IDs and Sarvam's own files: ignored by git, kept after the run
SPEAKERS = {True: "asha", False: "parent"}
THEN = """
A dub is in the demo now. Before you commit it, say so everywhere the site says Content Studio is untried:
  - frontend/src/lib/products.json: give Content Studio's "tried" today's date
  - README.md: give its row that date, count one product fewer as not yet tried live, and take out
    "No dub of the moment has been made yet, so the demo offers none."
  - then run `npm test` in frontend/ and `pytest` in backend/: they fail until all of these agree."""


class Overlapping(ValueError):
    """A dubbed turn cannot be put back whole and in its own place."""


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


def _silences(samples: array.array, start: int, end: int) -> list[tuple[int, int]]:
    """Every stretch of at least SILENCE with no speech in it, between two points."""
    found, since = [], None
    for at in range(start, end):
        if abs(samples[at]) <= QUIET:
            since = at if since is None else since
            continue
        if since is not None and at - since >= _samples(SILENCE):
            found.append((since, at))
        since = None
    if since is not None and end - since >= _samples(SILENCE):
        found.append((since, end))
    return found


def cuts(dubbed: array.array, places: list[Place], cues: list) -> list[tuple[int, int, Place]]:
    """Where a dubbed file is cut into its turns again: in real silence between two lines, or not at
    all. The silence has to end where the second line should begin, so that a pause inside the first
    line is not taken for the space after it."""
    edges = [0]
    for place, after in zip(places, places[1:]):
        earliest, latest = after.from_ - _samples(EARLY), after.from_ + _samples(LATE)
        quiet = _silences(dubbed, max(edges[-1], place.from_), min(latest, len(dubbed)))
        reaching = [(start, end) for start, end in quiet if end >= earliest]
        if not reaching:
            raise Overlapping("there is no silence between two of its lines, so neither can be cut out whole")
        start, end = min(reaching, key=lambda found: (abs(found[1] - after.from_), found[0] - found[1]))
        edges.append((start + end) // 2)
    for edge in edges[1:]:
        if any(_samples(start + STRADDLE) < edge < _samples(end - STRADDLE) for start, end, _ in cues):
            raise Overlapping("a subtitle runs across the space between two lines, so they cannot be told apart")
    edges.append(len(dubbed))
    return list(zip(edges, edges[1:], places))


def put_back(
    dubbed: dict[bool, array.array], pieces: dict[bool, list], turns: list[dict], length: int
) -> array.array:
    """Both speakers' dubbed turns, each where its original was, on the clip's clock."""
    track = array.array("h", bytes(2 * (length + _samples(SPILL))))
    last = 0
    for asha, file in dubbed.items():
        for start, end, place in pieces[asha]:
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


def moved(cues: list, pieces: list, asha: bool) -> list[dict]:
    """A job's subtitles, moved from its own file's clock to the clip's."""
    lines = []
    for start, end, text in cues:
        middle = _samples((start + end) / 2)
        for cut_from, cut_to, place in pieces:
            if cut_from <= middle < cut_to and text:
                shift = (place.at - place.from_) / RATE
                lines.append({"asha": asha, "start": round(max(start + shift, 0), 2),
                              "end": round(end + shift, 2), "text": text})
                break
    return lines


def _keep(path: Path, content: bytes) -> None:
    """Whole or not at all: a half-written file is not taken for a downloaded one."""
    part = path.with_suffix(path.suffix + ".part")
    part.write_bytes(content)
    part.replace(path)


def _record(folder: Path, state: dict) -> None:
    _keep(folder / "jobs.json", (json.dumps(state, indent=1) + "\n").encode())


def _file(folder: Path, language: str, asha: bool, kind: str) -> Path:
    return folder / f"{language}-{SPEAKERS[asha]}.{'wav' if kind == 'audio' else kind}"


def _missing(folder: Path, languages: list[str], asha: bool) -> list[tuple[str, str]]:
    return [(language, kind) for language in languages for kind in dubbing.EXPORTS
            if not _file(folder, language, asha, kind).exists()]


def runs(work: Path) -> list[Path]:
    """The folders of runs whose jobs may have been started and whose dubs are not all saved, newest last."""
    found = []
    for path in sorted(work.glob("*/jobs.json"), key=lambda p: p.stat().st_mtime):
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("started") and not state.get("done"):
            found.append(path.parent)
    return found


async def download(client, folder: Path, jobs: dict, languages: list[str], every: float, within: float) -> None:
    """Every file of every job that is not here yet, before any is worked on."""
    for asha, job in jobs.items():
        wanted = _missing(folder, languages, asha)
        if not wanted:
            continue
        ready = await dubbing.finished(client, job, languages, every, within)
        for language, kind in wanted:
            if (language, kind) in ready:
                content = await dubbing.fetch(client, ready[language, kind], every, within)
                _keep(_file(folder, language, asha, kind), content)


def assemble(folder: Path, out: Path) -> bool:
    """A dub for each language whose files are all here, from the kept files: nothing is sent."""
    state = json.loads((folder / "jobs.json").read_text(encoding="utf-8"))
    sound, moment, turns, _ = the_clip()
    clip = decode(sound, ".m4a")
    voices = {asha: state["voices"][name] for asha, name in SPEAKERS.items()}
    places = {asha: one_speaker(clip, turns, asha)[1] for asha in SPEAKERS}
    data = json.loads(rebuild_demo.DATA.read_text(encoding="utf-8"))
    manifest = out / rebuild_demo.DUBS.name
    saved = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    saved = json.loads(rebuild_demo.dubs(data, saved))
    out.mkdir(parents=True, exist_ok=True)
    whole, made = True, False
    for language in state["languages"]:
        if any(_missing(folder, [language], asha) for asha in SPEAKERS):
            print(f"{language}: not dubbed for both speakers. Nothing was saved for it.")
            whole = False
            continue
        dubbed, pieces, lines = {}, {}, []
        try:
            for asha in SPEAKERS:
                dubbed[asha] = decode(_file(folder, language, asha, "audio").read_bytes(), ".wav")
                cues = subtitles(_file(folder, language, asha, "srt").read_bytes().decode("utf-8-sig"))
                pieces[asha] = cuts(dubbed[asha], places[asha], cues)
                lines += moved(cues, pieces[asha], asha)
            track = put_back(dubbed, pieces, turns, len(clip))
        except Overlapping as e:
            print(f"{language}: {e}. Nothing was saved for it. Sarvam's files are in {folder}")
            whole = False
            continue
        name = f"{moment['call']}-moment.{language}.m4a"
        encode(track, out / name)
        saved["dubs"][language] = {
            "file": name,
            "sha256": sha256((out / name).read_bytes()).hexdigest(),
            "on": state["made"],
            "voices": {"asha": voices[True], "parent": voices[False]},
            "lines": sorted(lines, key=lambda line: line["start"]),
        }
        manifest.write_text(json.dumps(saved, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{language}: saved {name}")
        made = True
    if whole:
        _record(folder, state | {"done": True})
    if made:
        print(THEN)
    return whole


async def start(client, job: dubbing.Job, every: float, within: float) -> None:
    """Sent once. If the answer is lost, the job is looked at: it may have started."""
    try:
        await dubbing.start(client, job)
    except dubbing.DubbingFailed as e:
        if (await dubbing.status(client, job, every, within)).status == "not_started":
            raise
        print(f"The answer to starting {job.id} was lost ({e}), but it is running.")


async def dub(wanted: list[str], voices: dict[bool, str], work: Path, out: Path, every: float, within: float) -> bool:
    """The paid run: both jobs, then every file, then the dubs. False if any language was missed."""
    sound, moment, turns, source = the_clip()
    clip = decode(sound, ".m4a")
    files = {asha: one_speaker(clip, turns, asha)[0] for asha in voices}
    async with httpx.AsyncClient(timeout=dubbing.TIMEOUT_SECONDS) as client:
        # Both are made before either is uploaded: a refused voice then costs nothing.
        jobs = {
            asha: await dubbing.create(client, source, wanted, voice, f"demo-{SPEAKERS[asha]}")
            for asha, voice in voices.items()
        }
        folder = work / re.sub(r"[^A-Za-z0-9_-]", "_", jobs[True].id)
        folder.mkdir(parents=True, exist_ok=True)
        state = {
            "made": date.today().isoformat(),
            "clip_sha256": moment["sha256"],
            "languages": wanted,
            "voices": {SPEAKERS[asha]: voice for asha, voice in voices.items()},
            "jobs": {SPEAKERS[asha]: job.id for asha, job in jobs.items()},
        }
        _record(folder, state)
        print(f"Jobs {jobs[True].id} (Asha) and {jobs[False].id} (the parent) are made, and written to {folder}")
        with tempfile.TemporaryDirectory() as scratch:
            for asha, job in jobs.items():
                path = Path(scratch) / "turns.wav"
                wav(files[asha], path)
                await dubbing.upload(client, job, path.read_bytes())
        # Said before the first one is sent: from here a job may have been paid for, whatever answers.
        _record(folder, state | {"started": True})
        for job in jobs.values():
            await start(client, job, every, within)
        print("Both jobs are running. This takes a few minutes.")
        await download(client, folder, jobs, wanted, every, within)
    return assemble(folder, out)


async def resume(folder: Path, out: Path, every: float, within: float) -> bool:
    """Finish a run that stopped. It looks and downloads: it never makes or starts a job."""
    state = json.loads((folder / "jobs.json").read_text(encoding="utf-8"))
    if state["clip_sha256"] != the_clip()[1]["sha256"]:
        sys.exit("The clip has been cut again since that run. Its files are of another clip.")
    jobs = {asha: dubbing.Job(state["jobs"][name], "") for asha, name in SPEAKERS.items()}
    async with httpx.AsyncClient(timeout=dubbing.TIMEOUT_SECONDS) as client:
        for asha, job in jobs.items():
            if not _missing(folder, state["languages"], asha):
                continue
            if (await dubbing.status(client, job, every, within)).status == "not_started":
                raise dubbing.DubbingFailed(
                    f"Job {job.id} was never started, so it cost nothing, and nothing is started here. To make the "
                    "dub, run without --resume: that pays for both jobs again."
                )
        await download(client, folder, jobs, state["languages"], every, within)
    return assemble(folder, out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--languages", nargs="+", default=["hi-IN", "en-IN"], choices=dubbing.TARGETS)
    parser.add_argument("--asha-voice", default="ishita", help="Asha's ready-made voice")
    parser.add_argument("--parent-voice", default="ritu", help="the parent's, which must be another one")
    parser.add_argument("--resume", nargs="?", const="", metavar="FOLDER",
                        help="finish a stopped run (the newest, or FOLDER) without spending anything")
    parser.add_argument("--out", type=Path, default=rebuild_demo.SOUNDS, help="folder for the sound and dubs.json")
    parser.add_argument("--work", type=Path, default=WORK, help="folder for job IDs and Sarvam's own files")
    parser.add_argument("--every", type=float, default=15.0, help="seconds between two looks at a job")
    args = parser.parse_args(argv)
    if not settings.SARVAM_API_KEY:
        sys.exit("Set SARVAM_API_KEY in the environment or .env first.")
    if args.resume is not None:
        found = [Path(args.resume)] if args.resume else runs(args.work)[-1:]
        if not found or not (found[0] / "jobs.json").is_file():
            sys.exit("There is no stopped run to finish.")
        run = resume(found[0], args.out, args.every, WITHIN)
    else:
        if args.asha_voice == args.parent_voice:
            sys.exit("The two speakers need two voices.")
        wanted = list(dict.fromkeys(args.languages))
        sound, _, turns, _ = the_clip()
        lengths = [
            sum(t["end"] - t["start"] + 2 * PAD for t in turns if t["asha"] == asha)
            + GAP * (sum(t["asha"] == asha for t in turns) - 1)
            for asha in (True, False)
        ]
        if unfinished := runs(args.work):
            print(f"An earlier run was paid for and not saved. --resume finishes it, free: {unfinished[-1]}")
        print(
            f"This dubs {sum(lengths):.0f} seconds of the demo's own clip into {len(wanted)} language(s), as two "
            f"jobs: about ₹{dubbing.rupees(lengths, len(wanted)):.0f} of your Sarvam credits, before tax."
        )
        if input("Type yes to spend them: ").strip().lower() != "yes":
            print("Nothing was sent.")
            return 0
        voices = {True: args.asha_voice, False: args.parent_voice}
        run = dub(wanted, voices, args.work, args.out, args.every, WITHIN)
    try:
        return 0 if asyncio.run(run) else 1
    except dubbing.DubbingFailed as e:
        print(f"Stopped: {e}")
        if args.resume is None and (stopped := runs(args.work)):
            print(f"The jobs are kept in {stopped[-1]}. Run again with --resume: it makes and starts nothing, so it costs nothing.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
