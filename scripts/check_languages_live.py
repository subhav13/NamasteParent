#!/usr/bin/env python3
"""Try the ten call languages against the real Sarvam service. Opt-in: it costs a few rupees.

    backend/.venv/bin/python scripts/check_languages_live.py            # all ten
    backend/.venv/bin/python scripts/check_languages_live.py ta-IN od-IN

It uses SARVAM_API_KEY from the environment or .env. For each language it translates one
sentence, speaks the greeting with the voice a call would use, and sends that audio to Saaras.
It never dials anyone and never runs in CI. Listen to the audio: this prints what was heard,
and cannot tell you whether it sounds right. Audio is written outside the repository.
"""

import argparse
import asyncio
import base64
import json
import os
import sys
import tempfile
import wave
from pathlib import Path
from urllib.parse import urlencode

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
os.environ.setdefault("CRON_SECRET", "unused-by-this-script")  # the settings insist on one

from websockets.asyncio.client import connect  # noqa: E402

from app import languages  # noqa: E402
from app.services import sarvam_translate  # noqa: E402
from app.voice import sarvam_services  # noqa: E402
from app.voice.prompts import build_greeting  # noqa: E402
from app.voice.sarvam_bot import speech_settings  # noqa: E402
from config import settings  # noqa: E402

SENTENCE = "Did you sleep well last night?"
SAMPLE_RATE = 16000  # what Saaras takes, so Bulbul's audio can be sent straight back
TIMEOUT_SECONDS = 30


def _headers() -> dict:
    return {sarvam_services.AUTH_HEADER: settings.SARVAM_API_KEY}


async def speak(text: str, code: str, voice: str) -> bytes:
    query = urlencode({"model": settings.SARVAM_TTS_MODEL, "send_completion_event": "true"})
    config = {
        "speaker": voice,
        "language_code": code,
        "speech_sample_rate": SAMPLE_RATE,
        "output_audio_codec": "linear16",
        "min_buffer_size": 30,
    }
    audio = bytearray()
    async with connect(f"{sarvam_services.TTS_URL}?{query}", additional_headers=_headers()) as ws:
        for message in (
            {"type": "config", "data": config},
            {"type": "text", "data": {"text": text}},
            {"type": "flush"},
        ):
            await ws.send(json.dumps(message))
        async for raw in ws:
            message = json.loads(raw)
            kind, data = message.get("type"), message.get("data") or {}
            if kind == "audio":
                audio += base64.b64decode(data["audio"])
            elif kind == "error":
                raise RuntimeError(f"Bulbul error {data.get('code')}: {data.get('message')}")
            elif kind == "event" and data.get("event_type") == "final":
                break
    return bytes(audio)


async def hear(audio: bytes, code: str) -> str:
    query = urlencode(
        {
            "model": settings.SARVAM_STT_MODEL,
            "language_code": sarvam_services.REALTIME_STT_CODES.get(code, code),
            "mode": settings.SARVAM_STT_MODE,
            "stream_type": "fast",
            "endpointing": "manual",
            "encoding": "linear16",
            "sample_rate": SAMPLE_RATE,
        }
    )
    async with connect(f"{sarvam_services.STT_URL}?{query}", additional_headers=_headers()) as ws:
        await ws.send(json.dumps({"event": "speech_start"}))
        for start in range(0, len(audio), 3200):
            chunk = base64.b64encode(audio[start : start + 3200]).decode("ascii")
            await ws.send(json.dumps({"event": "audio_input", "audio": chunk}))
            await asyncio.sleep(0.02)
        await ws.send(json.dumps({"event": "speech_end"}))
        async for raw in ws:
            message = json.loads(raw)
            if message.get("event") == "error":
                raise RuntimeError(f"Saaras error {message.get('code')}")
            if message.get("event") == "transcript.final":
                return message.get("text") or ""
    raise RuntimeError("Saaras closed the connection without a transcript")


async def check(codes: list[str], out: Path) -> int:
    """The number of languages that failed."""
    failures = 0
    for code in codes:
        name = languages.CALL_LANGUAGES[code].name
        print(f"\n{name} ({code})")
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                translated = await sarvam_translate.translate(SENTENCE, "en-IN", code)
                print(f"  translated: {translated}")
                _, say, voice = speech_settings({"language": code})
                greeting = build_greeting({"language": code, "name": "Asha", "child_name": "Ravi"})
                audio = await speak(greeting, say, voice)
                if not audio:
                    raise RuntimeError("Bulbul sent no audio")
                path = out / f"greeting-{code}.wav"
                with wave.open(str(path), "wb") as file:
                    file.setnchannels(1)
                    file.setsampwidth(2)
                    file.setframerate(SAMPLE_RATE)
                    file.writeframes(audio)
                print(f"  spoken:     {path}  ({voice})")
                print(f"  greeting:   {greeting}")
                print(f"  heard:      {await hear(audio, code)}")
        except Exception as e:
            failures += 1
            print(f"  FAILED: {type(e).__name__}: {e}")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("codes", nargs="*", metavar="code", help="e.g. ta-IN; default: all ten")
    parser.add_argument("--out", type=Path, help="folder for the audio, outside the repository")
    args = parser.parse_args()
    if unknown := [c for c in args.codes if c not in languages.CALL_LANGUAGES]:
        parser.error(f"not a call language: {', '.join(unknown)}")
    if not settings.SARVAM_API_KEY:
        sys.exit("Set SARVAM_API_KEY in the environment or .env first.")
    out = (args.out or Path(tempfile.mkdtemp(prefix="namasteparent-voices-"))).resolve()
    if out.is_relative_to(REPO):
        sys.exit("Choose a folder outside the repository: audio must not be committed.")
    out.mkdir(parents=True, exist_ok=True)
    codes = args.codes or list(languages.CALL_LANGUAGES)
    failures = asyncio.run(check(codes, out))
    print(f"\n{len(codes) - failures} of {len(codes)} went through. Audio is in {out}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
