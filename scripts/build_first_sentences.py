#!/usr/bin/env python3
"""Fill the table of first sentences with the real Sarvam service. Opt-in: it costs a few rupees.

    backend/.venv/bin/python scripts/build_first_sentences.py --demo --dry-run   # what, and how much
    backend/.venv/bin/python scripts/build_first_sentences.py --demo             # about ₹4
    backend/.venv/bin/python scripts/build_first_sentences.py                    # all 25 in ten, about ₹40

It uses SARVAM_API_KEY from the environment or .env, never runs in CI, and only adds what is
missing: nothing already there is changed, so a sentence a speaker has checked stays as it is.

--demo gets what the demo shows: the English letters for its sentences and quotes, the few
translations a visitor's own changes to the sample prescription can call for, and Sunita's two
sentences spoken. Without it, every sentence is translated and written in English letters.

One Kannada sentence is left for a speaker to write. An answer in the wrong script is left out and said so. Run `npm test` in frontend/ afterwards,
read what changed, and listen to the new sound before committing it.
"""

import argparse
import asyncio
import json
import os
import sys
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
os.environ.setdefault("CRON_SECRET", "unused-by-this-script")  # the settings insist on one

from app import languages  # noqa: E402
from app.services import sarvam_translate, sarvam_transliterate, speech  # noqa: E402
from config import settings  # noqa: E402

TABLE = REPO / "frontend" / "src" / "lib" / "first_sentences.json"
DATA = REPO / "frontend" / "src" / "lib" / "demo" / "data.json"
SOUNDS = REPO / "frontend" / "public" / "demo"

SCRIPTS = {
    "hi-IN": "DEVANAGARI", "bn-IN": "BENGALI", "ta-IN": "TAMIL", "te-IN": "TELUGU",
    "mr-IN": "DEVANAGARI", "gu-IN": "GUJARATI", "kn-IN": "KANNADA", "ml-IN": "MALAYALAM",
    "pa-IN": "GURMUKHI", "od-IN": "ORIYA",
}
# What Basanti's card says first if a visitor moves her tablet before breakfast, or adds a visit.
EDGE = [("breakfast-before", "od-IN"), ("visit", "od-IN")]
# Sunita's card, which has no recording of the companion saying either.
SPOKEN = [("dinner-after", "hi-IN"), ("knee-stairs", "hi-IN")]
# Never filled by machine: the one translation recorded asked "do you still see?" where it meant
# pain (Review 10). A person who speaks it writes it, with "source": "checked".
HELD = {("knee-stairs", "kn-IN")}


def _foreign(text: str, *scripts: str) -> list[str]:
    """Letters of some other script. English words are mixed in by everyone, so Latin is allowed."""
    return [c for c in text if c.isalpha() and not unicodedata.name(c, "").startswith(("LATIN", *scripts))]


def quoted(data: dict) -> list[tuple[dict, str, str]]:
    """Each line of a recording the demo shows: where its letters go, its words, its language."""
    found = []
    for person in data["people"]:
        for call in person["calls"]:
            turns = call["transcript"].split("\n")
            log = call["log"]
            lines = [entry for entry in log.get("evidence", []) if entry["line"] is not None]
            lines += [log["family_line"]] if log.get("family_line") else []
            found += [(holder, turns[holder["line"]].partition(": ")[2], person["language"]) for holder in lines]
            if asked := call.get("asked"):
                found.append((asked, turns[asked["turn"]].partition(": ")[2], person["language"]))
    return found


async def build(table: dict, data: dict, demo: bool, sounds: Path, dry_run: bool) -> tuple[int, int]:
    """Add what is missing, in place. Returns the characters sent, or to be sent, and the failures."""
    characters = failures = 0

    async def ask(what: str, text: str, request):
        nonlocal characters, failures
        characters += len(text)
        if dry_run:
            print(f"  would get {what}")
            return None
        try:
            return await request()
        except Exception as e:
            failures += 1
            print(f"  FAILED {what}: {type(e).__name__}: {e}")
            return None

    def keep(what: str, answer: str, *scripts: str) -> bool:
        nonlocal failures
        if bad := _foreign(answer, *scripts):
            failures += 1
            print(f"  LEFT OUT {what}: it has letters of another script ({' '.join(bad)})")
        return not bad

    wanted = EDGE if demo else [(key, code) for key in table for code in languages.CALL_LANGUAGES]
    for key, code in wanted:
        if code in table[key] or (key, code) in HELD:
            continue
        english, what = table[key]["en"], f"{key} in {code}"
        text = await ask(what, english, lambda: sarvam_translate.translate(english, "en-IN", code))
        if text and keep(what, text, SCRIPTS[code]):
            table[key][code] = {"text": text, "source": "sarvam"}

    lines = [(entry, entry["text"], code) for row in table.values() for code, entry in row.items() if code != "en"]
    lines += quoted(data) if demo else []
    for holder, words, code in lines:
        if "latin" in holder:
            continue
        what = f"English letters for: {words}"
        written = await ask(what, words, lambda: sarvam_transliterate.transliterate(words, code))
        if written and keep(what, written):
            holder["latin"] = written

    for key, code in SPOKEN if demo else []:
        entry = table[key].get(code)
        if not entry or "sound" in entry:
            continue
        name = f"say-{key}-{code}.wav"
        audio = await ask(name, entry["text"], lambda: speech.speak(entry["text"], code, speech.voice_for(code)))
        if audio:
            (sounds / name).write_bytes(speech.wav(audio))
            entry["sound"] = name
    return characters, failures


def _write(path: Path, value: dict, indent: int) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--demo", action="store_true", help="only what the demo shows, and Sunita's sound")
    parser.add_argument("--dry-run", action="store_true", help="say what would be asked for, and ask for nothing")
    args = parser.parse_args(argv)
    if not args.dry_run and not settings.SARVAM_API_KEY:
        sys.exit("Set SARVAM_API_KEY in the environment or .env first.")
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    data = json.loads(DATA.read_text(encoding="utf-8"))
    try:
        characters, failures = asyncio.run(build(table, data, args.demo, SOUNDS, args.dry_run))
    finally:
        # What has been paid for is kept, also when a run is stopped halfway.
        if not args.dry_run:
            _write(TABLE, table, 2)
            _write(DATA, data, 1)
    print(f"\n{characters} characters {'to send' if args.dry_run else 'sent'}, {failures} failed or left out.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
