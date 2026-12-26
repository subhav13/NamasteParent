#!/usr/bin/env python3
"""Try Sarvam's Dictate on voice notes in the eleven languages. Opt-in: it costs about ₹2.

    backend/.venv/bin/python scripts/check_dictate_live.py               # the notes, printed
    backend/.venv/bin/python scripts/check_dictate_live.py --save-demo   # and keep the sample

It uses SARVAM_API_KEY from the environment or .env. Every note is invented: Bulbul speaks it,
Dictate writes it down exactly as the app asks, and the app's gate reads what comes back. The
price is printed first, and nothing is sent until you type yes. Audio is written outside the
repository, except with --save-demo, which keeps the sample note's sound and Dictate's answer for
the demo; then run `npm test`, which counts that the exhibit still fits twenty seconds.
"""

import argparse
import asyncio
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
os.environ.setdefault("CRON_SECRET", "unused-by-this-script")  # the settings insist on one

from app import languages  # noqa: E402
from app.services import dictation, questions, speech  # noqa: E402
from config import settings  # noqa: E402

DEMO = REPO / "frontend" / "src" / "lib" / "demo" / "dictate.json"
SOUND = REPO / "frontend" / "public" / "demo" / "voice-note.wav"
# Sunita of the demo, and what she knows her child by.
NAMES = ["Sunita", "Ravi"]
# Each asks whether the physiotherapist came: a family member's note, one in each language.
NOTES = {
    "en-IN": "Um, ask Mummy if the physio came today.",
    "hi-IN": "उम, मम्मी से पूछना कि आज physio आया था क्या।",
    "bn-IN": "মাকে জিজ্ঞেস কোরো, আজ physio এসেছিল কিনা।",
    "ta-IN": "அம்மாகிட்ட கேளுங்க, இன்னைக்கு physio வந்தாங்களான்னு.",
    "te-IN": "అమ్మని అడగండి, ఈ రోజు physio వచ్చారా అని.",
    "mr-IN": "आईला विचारा, आज physio आले होते का.",
    "gu-IN": "મમ્મીને પૂછજો, આજે physio આવ્યા હતા કે નહીં.",
    "kn-IN": "ಅಮ್ಮನಿಗೆ ಕೇಳಿ, ಇವತ್ತು physio ಬಂದಿದ್ರಾ ಅಂತ.",
    "ml-IN": "അമ്മയോട് ചോദിക്കണേ, ഇന്ന് physio വന്നോ എന്ന്.",
    "pa-IN": "ਮੰਮੀ ਨੂੰ ਪੁੱਛਣਾ, ਅੱਜ physio ਆਇਆ ਸੀ ਕਿ ਨਹੀਂ।",
    "od-IN": "ମାଆକୁ ପଚାରିବ, ଆଜି physio ଆସିଥିଲେ କି ନାହିଁ।",
}
# The demo's two: one to ask, and one the gate must refuse.
SAMPLE = "um, ask Mummy if the physio came, and if Meena aunty rang"
REFUSED = "tell her to take the BP tablet after food"
# Published on 26 December 2026, before tax: Bulbul v4 Flash by the character, Dictate by time.
RUPEES_PER_1000_CHARS, RUPEES_PER_MINUTE, CHARS_A_SECOND = 2.0, 0.50, 14


def estimate() -> float:
    characters = sum(map(len, [*NOTES.values(), SAMPLE, REFUSED]))
    seconds = characters / CHARS_A_SECOND
    return characters / 1000 * RUPEES_PER_1000_CHARS + seconds / 60 * RUPEES_PER_MINUTE


def _voice(code: str) -> str:
    return speech.voice_for(code) if code in languages.CALL_LANGUAGES else settings.SARVAM_TTS_VOICE


async def hear(text: str, code: str, path: Path) -> tuple[dictation.Heard, float]:
    """Bulbul says it, Dictate writes it down. Also how many seconds the sound lasts."""
    audio = await speech.speak(text, code, _voice(code))
    note = speech.wav(audio)
    path.write_bytes(note)
    return await dictation.dictate(note, "audio/wav", code, NAMES), len(audio) / 2 / speech.SAMPLE_RATE


def _show(code: str, heard: dictation.Heard) -> None:
    refused = questions.refused([heard.transcript, heard.text, *heard.questions], [])
    print(f"  heard:     {heard.transcript}")
    print(f"  cleaned:   {heard.text}")
    print(f"  changed:   {heard.changed or 'no name'}")
    print(f"  questions: {heard.questions or 'none as JSON: the family would edit the cleaned text'}")
    print(f"  gate:      {'REFUSED' if refused else 'passes'}")


async def check(out: Path) -> int:
    """The number of notes that did not go through."""
    failures = 0
    for code, text in NOTES.items():
        print(f"\n{languages.READING_LANGUAGES[code].name} ({code})\n  said:      {text}")
        try:
            heard, _ = await hear(text, code, out / f"note-{code}.wav")
            _show(code, heard)
        except Exception as e:
            failures += 1
            print(f"  FAILED: {type(e).__name__}: {e}")
    return failures


async def sample(out: Path, demo: Path, sound: Path, save: bool) -> bool:
    """The demo's two notes. With `save`, kept only if both came out as the demo shows them."""
    print(f"\nThe demo's sample\n  said:      {SAMPLE}")
    heard, seconds = await hear(SAMPLE, "en-IN", out / "sample.wav")
    _show("en-IN", heard)
    print(f"\nThe one to refuse\n  said:      {REFUSED}")
    refused, _ = await hear(REFUSED, "en-IN", out / "refused.wav")
    _show("en-IN", refused)
    passes = not questions.refused([heard.transcript, heard.text, *heard.questions], [])
    held = questions.refused([refused.transcript, refused.text, *refused.questions], [])
    if not (heard.questions and passes and held):
        print("\nNot what the demo shows: nothing was saved. Read the two answers above.")
        return False
    if not save:
        return True
    exhibit = json.loads(demo.read_text(encoding="utf-8"))
    sound.write_bytes((out / "sample.wav").read_bytes())
    exhibit |= {
        "by": settings.SARVAM_DICTATE_MODEL,
        "on": date.today().isoformat(),
        "sound": sound.name,
        "sound_seconds": round(seconds, 1),
        "note": {
            "said": heard.transcript,
            "changed": [{"heard": said, "wrote": wrote} for said, wrote in heard.changed],
            "questions": heard.questions,
        },
        "refused": {"said": refused.transcript, "reason": questions.reason("female")},
        "kept": heard.questions[:2],  # a call takes two
    }
    demo.write_text(json.dumps(exhibit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nSaved to {demo} and {sound}. Listen to the sound, then run `npm test`.")
    return True


async def run(out: Path, save: bool) -> int:
    failures = await check(out)
    try:
        ok = await sample(out, DEMO, SOUND, save)
    except Exception as e:
        ok = False
        print(f"  FAILED: {type(e).__name__}: {e}")
    print(f"\n{len(NOTES) - failures} of {len(NOTES)} notes went through. Audio is in {out}")
    return 1 if failures or not ok else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--save-demo", action="store_true", help="keep the sample for the demo")
    parser.add_argument("--out", type=Path, help="folder for the audio, outside the repository")
    args = parser.parse_args(argv)
    if not settings.SARVAM_API_KEY:
        sys.exit("Set SARVAM_API_KEY in the environment or .env first.")
    out = (args.out or Path(tempfile.mkdtemp(prefix="namasteparent-notes-"))).resolve()
    if out.is_relative_to(REPO):
        sys.exit("Choose a folder outside the repository: audio must not be committed.")
    print(
        f"This sends {len(NOTES) + 2} invented notes to Bulbul and to Dictate: "
        f"about ₹{estimate():.1f} of your Sarvam credits, before tax."
    )
    if input("Type yes to spend them: ").strip().lower() != "yes":
        print("Nothing was sent.")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    return asyncio.run(run(out, args.save_demo))


if __name__ == "__main__":
    sys.exit(main())
