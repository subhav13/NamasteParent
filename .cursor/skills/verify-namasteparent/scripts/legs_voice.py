#!/usr/bin/env python3
"""Drive the real Sarvam pipeline against local servers that imitate Sarvam's published API.

Not covered: Sarvam itself, a real phone line and Silero voice detection (a loudness
stand-in marks speech here).
"""

import argparse
import asyncio
import tempfile
import time
from pathlib import Path

from isolation import isolate
from proof import leg

parser = argparse.ArgumentParser()
parser.add_argument("--run", type=Path, required=True)
args = parser.parse_args()

isolate({"VOICE_PROVIDER": "sarvam", "SARVAM_API_KEY": "verify-sarvam-key"})

from fakes import HOLD, FakeSarvam, text_reply, until  # noqa: E402
from test_pipeline import CONTEXT, REPLIES, Harness  # noqa: E402
from test_spoken import SCRIPTS, scripts_used  # noqa: E402

from app import database, languages  # noqa: E402
from app.db.backends import SQLiteBackend  # noqa: E402
from app.services.dose_times import SLOTS  # noqa: E402
from app.voice import agent, sarvam_services, spoken as wording  # noqa: E402
from config import settings  # noqa: E402

FEATURE = "sarvam-voice-pipeline"
LIVE = ["Sarvam pipeline code", "STT, LLM and TTS clients over real sockets"]
MOCKED = ["Sarvam servers", "phone transport", "voice activity detector"]
HINDI = wording.SPOKEN["hi-IN"]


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
                await until(lambda: said(HINDI.retry[:10]))
                record.check("first timeout: asks the parent to repeat", True,
                             HINDI.retry)
                await call.say()
                await until(lambda: call.hung_up >= 1, timeout=30)
                record.check("second timeout: says goodbye",
                             any(HINDI.goodbye[-20:] in l
                                 for l in call.session.transcript), call.session.transcript[-1])
                record.check("hangs up and marks the call as our failure",
                             call.hung_up >= 1 and call.session.assistant_failed)
                record.data["sarvam"] = {"model_requests": len(server.llm_requests)}
                transcript(record, call.session)
        finally:
            sarvam_services.LLM_TIMEOUT_SECONDS = timeout
            await server.stop()


async def ten_languages() -> None:
    with leg(args.run, "voice-ten-languages", "languages-and-translation", LIVE, MOCKED) as record:
        lines = []
        for code in languages.CALL_LANGUAGES:
            server = await fake_sarvam()
            first, second = REPLIES[code]
            word, rest = second.split(" ", 1)
            server.llm_replies = [[{"content": f"{first} {word}"}, HOLD, {"content": f" {rest}"}]]
            said = lambda: " ".join(m["data"]["text"] for m in server.tts_messages
                                    if m["type"] == "text")
            problem, early, call = "", False, None
            try:
                async with Harness({**CONTEXT, "language": code}) as call:
                    await call.voice.greet()
                    await call.say()
                    await until(lambda: first in said())
                    early = rest not in said()
                    server.released.set()
                    await until(lambda: len(call.session.transcript) == 3)
            except Exception as error:
                problem = type(error).__name__
            finally:
                await server.stop()
            heard = [c["query"].get("language_code") for c in server.stt_connections[:1]]
            voiced = [(m["data"]["language_code"], m["data"]["speaker"])
                      for m in server.tts_messages[:1] if m["type"] == "config"]
            record.equal(f"{code}: Saaras is asked for the right code", heard,
                         ["or-IN" if code == "od-IN" else code])
            record.equal(f"{code}: Bulbul speaks it in its voice", voiced,
                         [(code, wording.SPOKEN[code].voice)])
            record.check(f"{code}: nothing Sarvam would refuse", not server.refused, server.refused)
            transcript_lines = call.session.transcript if call else []
            record.check(f"{code}: the greeting is in its script", bool(transcript_lines) and
                         SCRIPTS[code] in scripts_used(transcript_lines[0]))
            record.check(f"{code}: speech starts before the reply is finished", early, problem)
            record.data["sarvam"][code] = {"saaras": heard, "bulbul": voiced}
            lines += [f"--- {code}", *transcript_lines]
        path = "transcripts/voice-ten-languages.txt"
        (args.run / path).write_text("\n".join(lines) + "\n")
        record.data["artifacts"].append(path)


async def medicine_reminders() -> None:
    """From rows in a database to what the model is told, on a call through the real pipeline."""
    with leg(args.run, "voice-medicine-reminders", "prescriptions-and-reminders",
             [*LIVE, "database layer and schema", "call context"], MOCKED) as record:
        with tempfile.TemporaryDirectory(prefix="namasteparent-verify-voice-") as folder:
            database._backend = SQLiteBackend(Path(folder) / "calls.db")
            database.prepare()
            add = lambda table, **row: database.execute(database.table(table).insert(row))
            await add("users", id="u", email="family@example.com")
            await add("parents", id="p", user_id="u", name="Asha", phone_number="+919999900001",
                      daily_call_time="09:00")
            # At any hour, one of the day's times has come in the last 24 hours.
            always = {"kind": "medicine", "slots": list(SLOTS), "starts_on": "2026-01-01"}
            for paper, status in (("unconfirmed", "review"), ("confirmed", "confirmed")):
                await add("prescriptions", id=paper, parent_id="p", kind="prescription", status=status,
                          draft={"medicines": [{"name": "Readonlymol"}]})
            for paper, title, row in (("unconfirmed", "Draftamol", always),
                                      ("confirmed", "Metformin", always | {"strength": "500 mg"}),
                                      ("confirmed", "Laterol", always | {"starts_on": "2099-01-01"})):
                await add("care_reminders", id=title, parent_id="p", prescription_id=paper, title=title, **row)
            context = await agent._load_parent_context("p")
        server = await fake_sarvam()
        try:
            async with Harness({**CONTEXT, **context}) as call:
                await call.say()
                await until(lambda: len(call.session.transcript) >= 2)
                told = str(server.llm_requests[0]["body"]["messages"][0]["content"])
                transcript(record, call.session)
        finally:
            await server.stop()
        line = next((l for l in told.splitlines() if l.startswith("medicines_to_ask_about")), "")
        record.check("the model is told of the confirmed medicine that is due", "Metformin (" in line, line)
        record.check("never of one nobody confirmed", "Draftamol" not in told and "Readonlymol" not in told)
        record.check("nor of one that has not started", "Laterol" not in told)
        record.check("nor of any strength", "500 mg" not in told)
        record.check("and is told only to ask", "If they missed a medicine, never tell them to take it now" in told)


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
    await ten_languages()
    await medicine_reminders()
    provider_fallback()


asyncio.run(main())
