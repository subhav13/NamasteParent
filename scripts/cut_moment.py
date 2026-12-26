#!/usr/bin/env python3
"""Cut the demo's moment out of Basanti's recording. Run on a Mac, after the call is recorded again.

    backend/.venv/bin/python scripts/cut_moment.py

The landing page plays 22 seconds of the call: from Asha's question to "ask your doctor first". It is
a file of its own so that a phone can start it inside the tap, on any host, without seeking. Nothing
is spoken or changed: the sound is decoded, sliced and encoded again. `rebuild_demo.py --check` fails
if the recording or the cut has changed since this was run.

Only `from` and `to` in moment.json are chosen by hand.
"""

import hashlib
import json
import subprocess
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOMENT = ROOT / "frontend" / "src" / "lib" / "demo" / "moment.json"
SOUNDS = ROOT / "frontend" / "public" / "demo"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    moment = json.loads(MOMENT.read_text(encoding="utf-8"))
    recording, cut = SOUNDS / f"{moment['call']}.m4a", SOUNDS / f"{moment['call']}-moment.m4a"
    with tempfile.TemporaryDirectory() as scratch:
        whole, part = Path(scratch) / "whole.wav", Path(scratch) / "part.wav"
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16", recording, whole], check=True)
        with wave.open(str(whole), "rb") as source, wave.open(str(part), "wb") as target:
            rate = source.getframerate()
            source.setpos(round(moment["from"] * rate))
            target.setparams(source.getparams())
            target.writeframes(source.readframes(round((moment["to"] - moment["from"]) * rate)))
        # A higher rate than the recording's, so that encoding it twice costs little.
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "48000", part, cut], check=True)
    moment |= {"recording_sha256": _sha(recording), "sha256": _sha(cut)}
    MOMENT.write_text(json.dumps(moment, indent=1) + "\n", encoding="utf-8")
    print(f"Wrote {cut.name} and {MOMENT.name}.")


if __name__ == "__main__":
    main()
