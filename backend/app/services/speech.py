"""Bulbul, speaking one sentence for the family: what to say first when they ring.

The same request as the one that passed in all ten languages on 25 December, shared with
`scripts/check_languages_live.py`. Nothing sent or received is stored or logged.
"""

import asyncio
import base64
import io
import json
import wave
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from app import languages
from app.logger import logger
from app.voice import spoken
from config import settings

TTS_URL = "wss://api.sarvam.ai/text-to-speech/ws"
SAMPLE_RATE = 16000  # also what Saaras takes, so the audio can be sent straight back to it
TIMEOUT_SECONDS = 20
MAX_CHARS = 300  # a sentence or two, as one says on the phone

NOT_SET_UP = "Speech is not set up on this server."
BUSY = "The voice is busy. Please try again in a minute."


class SpeechFailed(RuntimeError):
    """The message is safe to show the family."""


def is_set_up() -> bool:
    return bool(settings.SARVAM_API_KEY)


def voice_for(code: str) -> str:
    """The voice their parent already knows: the one that calls them in this language."""
    # SARVAM_TTS_VOICE speaks the server's language; the others have their own voices.
    if code == languages.call_language(None):
        return settings.SARVAM_TTS_VOICE
    return spoken.SPOKEN[code].voice


async def speak(text: str, code: str, voice: str) -> bytes:
    """The sentence as 16 bit mono sound. One request, never retried."""
    query = urlencode({"model": settings.SARVAM_TTS_MODEL, "send_completion_event": "true"})
    config = {
        "speaker": voice,
        "language_code": code,
        "speech_sample_rate": SAMPLE_RATE,
        "output_audio_codec": "linear16",
        "min_buffer_size": 30,
    }
    audio = bytearray()
    headers = {"api-subscription-key": settings.SARVAM_API_KEY}
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            async with connect(f"{TTS_URL}?{query}", additional_headers=headers) as ws:
                for message in (
                    {"type": "config", "data": config},
                    {"type": "text", "data": {"text": text}},
                    {"type": "flush"},
                ):
                    await ws.send(json.dumps(message))
                finished = False
                async for raw in ws:
                    message = json.loads(raw)
                    kind, data = message.get("type"), message.get("data") or {}
                    if kind == "audio":
                        audio += base64.b64decode(data["audio"])
                    elif kind == "error":
                        logger.warning(f"[Speech] Bulbul error {data.get('code')}.")
                        raise SpeechFailed(BUSY)
                    elif kind == "event" and data.get("event_type") == "final":
                        finished = True
                        break
    except (TimeoutError, OSError, WebSocketException, ValueError, KeyError, TypeError) as e:
        logger.warning(f"[Speech] No sound from Sarvam ({type(e).__name__}).")
        raise SpeechFailed(BUSY) from e
    # A sentence cut off in the middle could say something else: all of it or none.
    if not finished or not audio:
        logger.warning("[Speech] Sarvam's sound was not complete.")
        raise SpeechFailed(BUSY)
    return bytes(audio)


def wav(audio: bytes) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(audio)
    return file.getvalue()
