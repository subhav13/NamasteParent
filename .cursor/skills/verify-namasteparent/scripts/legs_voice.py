#!/usr/bin/env python3
"""Drive the real Sarvam pipeline against local servers that imitate Sarvam's published API.

Not covered: Sarvam itself, a real phone line and Silero voice detection (a loudness
stand-in marks speech here).
"""

import argparse
import asyncio
import time
from pathlib import Path

from isolation import isolate
from proof import leg

parser = argparse.ArgumentParser()
parser.add_argument("--run", type=Path, required=True)
args = parser.parse_args()

isolate({"VOICE_PROVIDER": "sarvam", "SARVAM_API_KEY": "verify-sarvam-key"})

from fakes import FakeSarvam, text_reply, until  # noqa: E402
from test_pipeline import Harness  # noqa: E402

from app.voice import agent, sarvam_services  # noqa: E402
from config import settings  # noqa: E402

FEATURE = "sarvam-voice-pipeline"
LIVE = ["Sarvam pipeline code", "STT, LLM and TTS clients over real sockets"]
MOCKED = ["Sarvam servers", "phone transport", "voice activity detector"]


async def fake_sarvam() -> FakeSarvam:
    server = FakeSarvam()
    await server.start()
    sarvam_services.STT_URL, sarvam_services.TTS_URL = server.stt_url, server.tts_url
    settings.SARVAM_LLM_BASE_URL = server.llm_url
    return server


def transcript(record, session) -> None:
    path = f"transcripts/{record.data['leg']}.txt"
    (args.run / path).write_text("\n".join(session.transcript) + "\n")
    record.data["artifacts"].append(path)


async def round_trip() -> None:
    with leg(args.run, "voice-round-trip", FEATURE, LIVE, MOCKED) as record:
        server = await fake_sarvam()
        reply = "बहुत अच्छा। नींद कैसी रही?"
        server.llm_replies = [text_reply(reply)]
        try:
            async with Harness() as call:
                await call.say()
                spoken = time.monotonic()
                await until(lambda: len(call.transport.output().audio) > 0
                            and any(reply in line for line in call.session.transcript))
                audio = len(call.transport.output().audio)
                stt, tts = server.stt_connections[0], server.tts_connections[0]
                record.equal("Saaras model", stt["query"]["model"], "saaras:v4")
                record.equal("turns are ended by our detector", stt["query"]["endpointing"], "manual")
                record.equal("Sarvam 105B model", server.llm_requests[0]["body"]["model"],
                             "sarvam-105b-conversations")
                record.equal("Bulbul model", tts["query"]["model"], "bulbul:v4-flash")
                record.check("key goes in Sarvam's own header",
                             server.llm_requests[0]["headers"].get("api-subscription-key")
                             == "verify-sarvam-key"
                             and "Authorization" not in server.llm_requests[0]["headers"])
                record.check("reply audio played", audio > 0, f"{audio} bytes")
                record.check("both sides transcribed",
                             any(l.startswith("User:") for l in call.session.transcript)
                             and any(l.startswith("Assistant:") for l in call.session.transcript),
                             call.session.transcript)
                record.data["sarvam"] = {
                    "reply_audio_bytes": audio, "transcript_lines": len(call.session.transcript),
                    "wait_after_speech_ms": round((time.monotonic() - spoken) * 1000),
                }
                transcript(record, call.session)
        finally:
            await server.stop()


async def model_timeout() -> None:
    with leg(args.run, "voice-model-timeout-fallback", FEATURE, LIVE,
             [*MOCKED, "model timeout shortened to 1 second"]) as record:
        server = await fake_sarvam()
        server.llm_delay = 3
        timeout, sarvam_services.LLM_TIMEOUT_SECONDS = sarvam_services.LLM_TIMEOUT_SECONDS, 1
        try:
            async with Harness() as call:
                said = lambda line: any(line in m.get("data", {}).get("text", "")
                                        for m in server.tts_messages)
                await call.say()
                await until(lambda: said(sarvam_services.LLM_RETRY_LINE[:10]))
                record.check("first timeout: asks the parent to repeat", True,
                             sarvam_services.LLM_RETRY_LINE)
                await call.say()
                await until(lambda: call.hung_up >= 1, timeout=30)
                record.check("second timeout: says goodbye",
                             any(sarvam_services.LLM_GOODBYE_LINE[-20:] in l
                                 for l in call.session.transcript), call.session.transcript[-1])
                record.check("hangs up and marks the call as our failure",
                             call.hung_up >= 1 and call.session.assistant_failed)
                record.data["sarvam"] = {"model_requests": len(server.llm_requests)}
                transcript(record, call.session)
        finally:
            sarvam_services.LLM_TIMEOUT_SECONDS = timeout
            await server.stop()


def provider_fallback() -> None:
    with leg(args.run, "voice-provider-fallback", FEATURE, ["provider selection"], []) as record:
        def choose(sarvam, gemini):
            settings.SARVAM_API_KEY, settings.GEMINI_API_KEY = sarvam, gemini
            try:
                return agent.resolve_provider()
            except RuntimeError:
                return "refused"

        record.equal("both keys: Sarvam", choose("key", "key"), "sarvam")
        record.equal("no Sarvam key: Gemini Live", choose(None, "key"), "gemini_live")
        record.equal("no key at all: startup refused", choose(None, None), "refused")


async def main() -> None:
    await round_trip()
    await model_timeout()
    provider_fallback()


asyncio.run(main())
