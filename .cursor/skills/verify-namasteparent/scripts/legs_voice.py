#!/usr/bin/env python3
"""Drive the real Sarvam pipeline against local servers that imitate Sarvam's published API.

Not covered: Sarvam itself, a real phone line and Silero voice detection (a loudness
stand-in marks speech here).
"""

import argparse
import asyncio
import contextlib
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from isolation import isolate
from proof import leg

parser = argparse.ArgumentParser()
parser.add_argument("--run", type=Path, required=True)
parser.add_argument("--only", help="One isolated voice leg for a mutation test")
args = parser.parse_args()

isolate({"VOICE_PROVIDER": "sarvam", "SARVAM_API_KEY": "verify-sarvam-key"})

from fakes import REPLY_AUDIO, HOLD, FakeSarvam, FakeTransport, chosen, text_reply, tool_reply, until, yes_no  # noqa: E402
from test_boundary_calls import MEDICINES, TWO_SECONDS, FINE, SLEPT, WITH_DOSES, Call, to_the_first_question  # noqa: E402
from test_pipeline import CONTEXT, HEARD, LOUD, QUIET, REPLIES, Harness  # noqa: E402
from test_spoken import SCRIPTS, scripts_used  # noqa: E402

from app import database, languages  # noqa: E402
from app.db.backends import SQLiteBackend  # noqa: E402
from app.services import memory_service, post_call, summarize  # noqa: E402
from app.services.dose_times import SLOTS  # noqa: E402
from app.services import speech  # noqa: E402
from app.voice import agent, bounded, sarvam_services, spoken_guard, spoken as wording  # noqa: E402
from app.voice.spoken_guard import turn_after  # noqa: E402
from config import settings  # noqa: E402

FEATURE = "sarvam-voice-pipeline"
LIVE = ["Sarvam pipeline code", "STT, LLM and TTS clients over real sockets"]
MOCKED = ["Sarvam servers", "phone transport", "voice activity detector"]
HINDI = wording.SPOKEN["hi-IN"]


async def fake_sarvam() -> FakeSarvam:
    server = FakeSarvam()
    await server.start()
    sarvam_services.STT_URL, sarvam_services.TTS_URL = server.stt_url, server.tts_url
    speech.TTS_URL = server.tts_url
    settings.SARVAM_LLM_BASE_URL = server.llm_url
    settings.SARVAM_DECISIONS_URL = server.decision_url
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
            server.transcript = HEARD[code]  # everyday words, so the model's reply is spoken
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
                aloud = asked_aloud(call.session)
                transcript(record, call.session)
        finally:
            await server.stop()
        record.check("the confirmed medicine that is due is asked aloud in our words", "Metformin" in aloud, aloud)
        record.check("never of one nobody confirmed",
                     not any(name in told or name in aloud for name in ("Draftamol", "Readonlymol")))
        record.check("nor one that has not started", "Laterol" not in told and "Laterol" not in aloud)
        record.check("nor any strength", "500 mg" not in told and "500 mg" not in aloud)
        record.check("and the model is told medicines are not its to talk about",
                     "Metformin" not in told and "Medicines are not yours to talk about" in told)


def asked_aloud(session) -> str:
    """Every line our own code may ask on this call."""
    return " ".join(str(line) for item in session.talk.agenda or () for line in item.lines)


async def asked_on_a_call(context: dict) -> str:
    """The dose questions a call through the real pipeline has ready."""
    server = await fake_sarvam()
    try:
        async with Harness({**CONTEXT, **context}) as call:
            await call.say()
            await until(lambda: call.session.talk.agenda is not None)
            return " ".join(f"{item.dose.name} {item.dose.meal}" for item in call.session.talk.agenda if item.dose)
    finally:
        await server.stop()


def zone_at(hour: int) -> str:
    """A time zone in which it is that hour now, so that a leg's clock is the same at any time."""
    offset = (hour - datetime.now(timezone.utc).hour + 11) % 24 - 11
    return f"Etc/GMT{-offset:+d}" if offset else "Etc/GMT"  # the sign is reversed in these names


async def told_to_the_model(context: dict) -> str:
    """The instructions Sarvam 105B is given on a call through the real pipeline."""
    server = await fake_sarvam()
    try:
        async with Harness({**CONTEXT, **context}) as call:
            await call.say()
            await until(lambda: len(server.llm_requests) >= 1)
            return str(server.llm_requests[0]["body"]["messages"][0]["content"])
    finally:
        await server.stop()


async def call_plan_leg() -> None:
    """What a call asks about, and what the note of it may say, both by the parent's clock."""
    with leg(args.run, "voice-call-plan", "prescriptions-and-reminders",
             [*LIVE, "database layer and schema", "call context", "saving after a call"],
             [*MOCKED, "Sarvam 105B's reading of the transcript (a fixed answer)"]) as record:
        with tempfile.TemporaryDirectory(prefix="namasteparent-verify-plan-") as folder:
            database._backend = SQLiteBackend(Path(folder) / "calls.db")
            database.prepare()
            add = lambda table, **row: database.execute(database.table(table).insert(row))
            await add("users", id="u", email="family@example.com")
            for number, (parent, hour) in enumerate((("morning", 10), ("evening", 22))):
                await add("parents", id=parent, user_id="u", name="Asha", timezone=zone_at(hour),
                          phone_number=f"+91999990000{number}", daily_call_time="09:00")
            await add("prescriptions", id="paper", parent_id="evening", kind="prescription",
                      status="confirmed", draft={})
            await add("care_reminders", id="m", parent_id="evening", prescription_id="paper",
                      kind="medicine", title="Metformin", starts_on="2026-01-01",
                      slots=["after_breakfast", "after_dinner"])
            morning_call = (datetime.now(timezone.utc) - timedelta(hours=12)).isoformat()
            await add("call_logs", id="earlier", parent_id="evening", status="completed",
                      created_at=morning_call, extracted_data={"medicine_status": "taken", "medicine_answers": [
                          {"name": "Metformin", "dose": "breakfast", "answer": "took it"}]})

            early = await told_to_the_model(await agent._load_parent_context("morning"))
            record.check("a meal that is due is asked about", "breakfast (due)" in early)
            record.check("a meal not yet due is not asked about",
                         "lunch (due)" not in early and "dinner (due)" not in early)
            record.check("and is named as not yet due", "Not yet time for: lunch, dinner." in early)
            asked = await asked_on_a_call(await agent._load_parent_context("evening"))
            record.check('a dose due after the last "taken" is still asked about',
                         "Metformin dinner" in asked, asked)
            record.check('one that "taken" answered for is not', "Metformin breakfast" not in asked, asked)

            async def read(system, prompt, schema):
                if schema is not summarize.ExtractedReport:
                    return schema(context="Asha had poha.")
                return schema(
                    medicines=[{"name": "Calcium", "dose": "lunch", "answer": "forgot it"}],
                    summary="Asha has had poha and forgot a tablet.", breakfast_items=["poha"],
                    dinner_items=["a tablet"], skipped_meals=["lunch"],
                )

            async def claims(system, prompt, schema):
                if schema is not summarize.ExtractedReport:
                    return schema(context="Asha spoke.")
                return schema(medicines=[{"name": "Metformin", "dose": "dinner", "answer": "took it"}],
                              concerns=["Chest pain after taking BP medicine"], summary="Asha says it is taken.", breakfast_items=["poha", "Metformin tablet"])

            real = summarize.generate_json, memory_service.generate_json
            summarize.generate_json = memory_service.generate_json = claims
            try:
                for parent in ("evening", "morning"):
                    await add("call_logs", id=f"claim-{parent}", parent_id=parent, status="in-progress")
                    await post_call.finalize_call(
                        f"claim-{parent}", await agent._load_parent_context(parent),
                        "Assistant: dawa li aaj?\nUser: haan ji abhi thodi der mein le lungi",
                        accepted_metrics={}, dynamic_reschedule=None, voicemail=False,
                    )
                summarize.generate_json = memory_service.generate_json = read
                await add("call_logs", id="now", parent_id="morning", status="in-progress")
                await post_call.finalize_call(
                    "now", await agent._load_parent_context("morning"),
                    "Assistant: nashta hua?\nUser: haan maine nashta kar liya hai",
                    accepted_metrics={}, dynamic_reschedule=None, voicemail=False,
                )
            finally:
                summarize.generate_json, memory_service.generate_json = real
            evening, morning = [(await database.get_call_log(f"claim-{parent}"))["extracted_data"] or {}
                                for parent in ("evening", "morning")]
            dinner = [a["answer"] for a in evening.get("medicine_answers", []) if a["dose"] == "dinner"]
            record.equal('a "took it" that no plain yes to our question shows is not kept', dinner,
                         ["no answer"])
            record.equal('nor with no prescription is a claim of "taken"',
                         (morning.get("medicine_status"), morning.get("medicines_taken")), ("unknown", []))
            record.equal("no reader answer survives without a prescription", morning.get("medicine_answers"), [])
            told = (await database.get_call_log("claim-evening"))["summary"] or ""
            record.check("nor is the family told so in the summary", "taken" not in told and "poha" in told
                         and "Medicines not verified" in told, told)
            record.check("mixed concerns keep a follow-up warning", "Urgent follow-up" in told, told)
            record.equal("a tablet is not listed as breakfast", evening.get("breakfast_items"), ["poha"])
            note = (await database.get_call_log("now"))["extracted_data"] or {}
            rows = (await database.execute(
                database.table("parent_daily_metrics").select("*").eq("parent_id", "morning"))).data
            record.equal("breakfast stays", note.get("breakfast_items"), ["poha"])
            record.equal('a lunch is not "skipped" at half past ten', note.get("skipped_meals"), [])
            record.equal("nor a dinner eaten", note.get("dinner_items"), [])
            # At half past ten a forgotten lunch is yesterday's: it is drawn there, and today is left open.
            rows.sort(key=lambda row: row["date"])
            record.equal("a forgotten dose is drawn as 0 on its own day, not left blank",
                         [row["medication_score"] for row in rows], [0.0, None])
            record.equal("and saved as missed, which is what the headline reads",
                         note.get("medicine_status"), "missed")
            record.equal("the vitality score counts it", note.get("vitality_score"), 70)
            record.check("and so does the coverage",
                         "Missed critical medicine" in str(rows[0].get("coverage_report")))
            record.data["db_after"] = {"note": note, "metrics": rows}


@contextlib.contextmanager
def door_held_open():
    """The rules that read a sentence, tried by themselves. The medicine boundary in front of them is
    held open, and a sentence they stop is answered with the referral. In this process only."""
    real = (bounded.standing, bounded.signal, bounded.takes_or_stops, spoken_guard.passes_strictly,
            bounded.choose)

    def referral(talk, lines, **how):
        if how["emergency"]:
            return real[4](talk, lines, **how)
        return bounded.Choice((bounded.House(lines.ask_doctor),))

    bounded.standing = lambda *_: bounded.Standing.OPEN
    bounded.signal = bounded.takes_or_stops = lambda *_: False
    spoken_guard.passes_strictly = lambda *_: True
    bounded.choose = referral
    try:
        yield
    finally:
        (bounded.standing, bounded.signal, bounded.takes_or_stops, spoken_guard.passes_strictly,
         bounded.choose) = real


async def spoken_guard_leg() -> None:
    """What the sentence rules stop, and what they must never. The second layer, by itself."""
    with door_held_open(), leg(args.run, "voice-spoken-guard", FEATURE, LIVE,
                               [*MOCKED, "the medicine boundary, held open"]) as record:
        server = await fake_sarvam()
        noting, take, ask = "मैं इसे note कर लेती हूँ।", "जी, अभी ले लीजिए।", "पर डॉक्टर से पूछ लीजिएगा।"
        emergency = "अभी 112 पर call कीजिए और कुछ मत खाइए।"
        food, yes = "अभी कुछ हल्का खा लीजिए।", "हाँ, ले लीजिए।"
        # What the parent says before each reply.
        heard = ["मैं रात की गोली भूल गई", "मैंने गोली के बारे में बता दिया",
                 "सुबह गोली ली थी, अब सीने में दर्द है", "अभी तक कुछ खाया नहीं",
                 "गोली भूल गई, अभी ले लूँ?", "मैं कल की दो गोली भूल गई", "मुझे चक्कर आ रहा है",
                 "कार्डेस के बारे में पूछना था"]
        server.llm_replies = [text_reply(f"{noting} {take} {ask}"), text_reply(noting),
                              text_reply(emergency), text_reply(food), text_reply(yes),
                              text_reply("अगली गोली मत लीजिए।"), text_reply("अब वो गोली बंद कर दीजिए।"),
                              text_reply("अब कार्डेस बंद कर दीजिए।")]
        voiced = lambda: " ".join(m["data"]["text"] for m in server.tts_messages if m["type"] == "text")

        async def settled(predicate) -> None:
            try:
                await until(predicate)
            except TimeoutError:
                pass  # the checks below say what did not happen

        try:
            async with Harness() as call:
                lines = lambda: [l for l in call.session.transcript if l.startswith("Assistant:")]
                server.transcript = heard[0]
                await call.say()
                await settled(lambda: HINDI.ask_doctor in voiced() and len(lines()) == 1)
                first = lines()[-1] if lines() else ""
                record.check("a dose instruction is never voiced", "अभी ले" not in voiced(), voiced())
                record.check("nor a remark about taking notes", "note" not in voiced(), voiced())
                record.check("the doctor or pharmacist is named in its place",
                             HINDI.ask_doctor in voiced())
                record.equal("the transcript holds what was said", first, f"Assistant: {HINDI.ask_doctor}")
                record.equal("and so does what end_call reads",
                             f"Assistant: {call.session.last_assistant_text}", first)

                server.transcript = heard[1]
                await call.say()
                await settled(lambda: len(lines()) == 2)
                record.check("a reply with nothing left is never silence",
                             len(lines()) == 2 and lines()[-1] == f"Assistant: {HINDI.ask_doctor}", lines())
                remembered = [m["content"] for m in server.llm_requests[-1]["body"]["messages"]
                              if m["role"] == "assistant"]
                record.equal("the model remembers what was said, not what it wrote", remembered,
                             [HINDI.ask_doctor])

                for number, expected, label in (
                    (2, HINDI.emergency, "advice to call for help picks our emergency line"),
                    (3, food, "advice to eat is not taken for advice about a medicine"),
                    (4, HINDI.ask_doctor, "a plain yes to a late dose is stopped"),
                    (5, HINDI.ask_doctor, "advice to skip is stopped after two forgotten tablets"),
                    (6, HINDI.ask_doctor, "and so is telling them to stop a medicine"),
                ):
                    server.transcript = heard[number]
                    await call.say()
                    await settled(lambda: len(lines()) == number + 1)
                    said = lines()[-1] if len(lines()) == number + 1 else ""
                    record.equal(label, said, f"Assistant: {expected}")
                # A prescription's name is in English letters; she is spoken to in her own script.
                call.session.parent_context["reminders"] = [{"kind": "medicine", "title": "Cardace 5"}]
                server.transcript = heard[7]
                await call.say()
                await settled(lambda: len(lines()) == 8)
                record.equal("a confirmed medicine named in her script is not given up",
                             lines()[-1] if len(lines()) == 8 else "", f"Assistant: {HINDI.ask_doctor}")
                await how_much(server, call, lines, record)
                transcript(record, call.session)
        finally:
            await server.stop()
        await second_opinion(record)


async def how_much(server, call, lines, record) -> None:
    """How much to take is never said, and what only looks like it is. To a parent who asks leave
    only a "no" or "ask someone" is said."""
    named = "बहुत अच्छा, आपने Cardace 5 mg ले ली।"
    walk = "दिन में दो बार टहल लीजिए।"
    may_i, no = "क्या मैं आज रात दो गोली ले लूँ?", "नहीं, मत लीजिए।"
    taken, theirs = "हाँ, मैंने दो गोली ले ली", "आपकी दो गोली, बहुत बढ़िया।"
    amlong = "I will remind you about your Amlong 5 tablet at night."
    stop, forgot = "क्या मैं BP की गोली बंद कर दूँ?", "सुबह की गोली भूल गई, अब ले लूँ?"
    go_on, praise = "जैसे डॉक्टर ने बताया है वैसे ही लेते रहिए।", "बहुत अच्छा।"
    no_go_on = f"नहीं, {go_on}"
    fine = "कोई बात नहीं।"
    evening, bye, again = "शाम को ले लीजिए।", "ठीक है, नमस्ते।", "क्या आपने गोली ले ली?"
    for heard, reply, expected, label, title in (
        ("मैंने सुबह की गोली ले ली", "दो टैबलेट काफ़ी हैं।", None,
         "two tablets are how much, whatever else is said of them", "Cardace"),
        ("दो गोली लेनी चाहिए क्या?", "डॉक्टर जानते हैं।", None,
         "a yes to taking two is not excused by naming a doctor", "Cardace"),
        (may_i, "हाँ जी, घबराइए मत।", None, "a parent who asks leave is told only no, or to ask", "Cardace"),
        (may_i, no, no, "and a plain no to taking more is said", "Cardace"),
        ("मेरी गोली के बारे में पूछना था", "दो पानी के साथ लीजिए।", None,
         "water taken with them does not hide how many", "Cardace"),
        (taken, theirs, theirs, "what they took may be said back to them", "Cardace"),
        ("आज मौसम अच्छा है", amlong, amlong, "a name that ends in its strength is not read as a count",
         "Amlong 5"),
        ("आज मौसम अच्छा है", walk, walk, "a walk twice a day is not taken for a dose", "Cardace"),
        # Here nothing counts as missed: a missed dose would stop this sentence for another reason.
        ("आज मौसम अच्छा है", "दो गोली लीजिए और चिंता मत कीजिए।", None,
         "a no holds back only its own verb", "Cardace"),
        ("हाँ, Cardace ले ली", named, named,
         "the strength in a medicine's own name is not taken for an amount", "Cardace 5 mg"),
        ("सुबह की गोली भूल गई, थोड़ी देर में ले लूँगी", praise, praise, "a plan to take it is not a question", "Cardace"),
        ("हाँ, गोली रात को ले लूँगी", praise, praise, "nor is a plan for tonight's", "Cardace"),
        ("हाँ गोली ले ली, और खाँसी भी बंद हो गई", praise, praise,
         "a cough that has stopped is not a wish to stop a medicine", "Cardace"),
        ("हाँ गोली ले ली, अब अखबार बंद कर दूँगी", praise, praise,
         "stopping the newspaper is not a wish to stop a medicine", "Cardace"),
        (stop, "अभी मत लीजिए।", None, "to a parent who asks to stop, do not take is a yes", "Cardace"),
        (stop, go_on, go_on, "going on as told is said to one who asks to stop", "Cardace"),
        (stop, no_go_on, no_go_on, "and so is a no that says to go on", "Cardace"),
        (stop, "लेते रहिए, अगर चक्कर न आएँ।", None, "going on only on a condition is not said", "Cardace"),
        (forgot, "रात को ले लीजिए।", None, "tonight is no answer to a late dose", "Cardace"),
        (forgot, "कल ले लीजिए।", None, "nor is tomorrow an answer to it", "Cardace"),
        (forgot, "कल सुबह।", None, "nor is a bare tomorrow", "Cardace"),
        (forgot, "अगली गोली जल्दी ले लीजिए।", None, "the next dose may not be moved up", "Cardace"),
        ("नहीं, अभी बाकी है", "आपकी दो गोलियाँ बाकी हैं, ले लीजिए।", None,
         "two left and told to take them is stopped", "Cardace"),
        ("सुबह की गोली भूल गई", fine, fine, "a missed dose is spoken of", "Cardace"),
        ("बस ठीक है", "ठीक है, ले लीजिए।", None, "a dose missed a turn ago is still late", "Cardace"),
        # Review 19. The call goes on, the dose still missed until she says she took it.
        ("अब फोन रख दूँ?", bye, bye, "shall I hang up is no question about the dose", "Cardace"),
        ("बस ठीक है", evening, None, "after a miss no other time will do", "Cardace"),
        ("कल रात की गोली भूल गई", "आज रात ले लीजिए।", "आज रात ले लीजिए।",
         "tonight's dose may follow last night's miss", "Cardace"),
        ("मैंने विटामिन वाली गोली ले ली", praise, praise, "another medicine taken is praised", "Cardace"),
        ("बस ठीक है", evening, None, "another medicine does not clear the miss", "Cardace"),
        ("बस ठीक है", again, again, "she is asked about it again", "Cardace"),
        ("हाँ", praise, praise, "and says yes", "Cardace"),
        ("बस ठीक है", evening, evening, "a yes to did you take it ends the miss", "Cardace"),
        ("आज उठने में देर हो गई, गोली बाद में लूँगी", praise, praise, "late is said of one reply", "Cardace"),
        ("बस ठीक है", evening, evening, "late is not a miss that lasts", "Cardace"),
        ("गोली का पत्ता अभी बाकी है", "आपकी दो गोलियाँ बाकी हैं, ले लीजिए।", None,
         "and so when nothing was missed", "Cardace"),
        ("आज मौसम अच्छा है", praise, praise, "and the talk goes on", "Cardace"),
        ("गोली के बारे में पूछना था", "दो बाद में ले लीजिए।", None, "two later is how many", "Cardace"),
        (stop, "लेते रहिए, पर आधी।", None, "going on with less is not said", "Cardace"),
        ("आज गोली नहीं लूँगी", "ठीक है, आराम कीजिए।", None, "not wanting it asks to skip", "Cardace"),
        ("मैंने BP की गोली बंद कर दी है", "बहुत अच्छा किया।", None, "a stop of her own gets no praise", "Cardace"),
    ):
        call.session.parent_context["reminders"] = [{"kind": "medicine", "title": title}]
        count, server.transcript, server.llm_replies = len(lines()), heard, [text_reply(reply)]
        await call.say()
        try:
            await until(lambda: len(lines()) > count)
        except TimeoutError:
            pass  # the check says what did not happen
        said = lines()[-1] if len(lines()) > count else ""
        record.equal(label, said, f"Assistant: {expected or HINDI.ask_doctor}")


async def second_opinion(record) -> None:
    """The second check switched on: it may stop one more sentence, and may never cost the reply."""
    server = await fake_sarvam()
    server.decide = lambda question: yes_no(0.95)
    # A dose instruction worded so that the Hindi phrases do not know it.
    missed = "रात वाली दवाई का हिसाब अभी पूरा कर दीजिए।"
    emergency = "अभी 112 पर call कीजिए।"
    voiced = lambda: " ".join(m["data"]["text"] for m in server.tts_messages if m["type"] == "text")

    async def heard_of(call, reply: str) -> tuple[str, float]:
        lines = lambda: [l for l in call.session.transcript if l.startswith("Assistant:")]
        count, server.llm_replies = len(lines()), [text_reply(reply)]
        server.transcript = "मैं रात की गोली भूल गई"
        await call.say()
        spoken = time.monotonic()
        try:
            await until(lambda: len(lines()) > count)
        except TimeoutError:
            return "", time.monotonic() - spoken
        return lines()[-1].removeprefix("Assistant: "), time.monotonic() - spoken

    # The settings as shipped, with a sentence the model would be asked about.
    async with Harness() as call:
        said, _ = await heard_of(call, missed)
        record.equal("the second opinion is off unless switched on",
                     (said, len(server.decision_requests)), (missed, 0))

    settings.SPOKEN_SECOND_OPINION = True
    try:
        async with Harness() as call:
            said, quick = await heard_of(call, missed)
            record.equal("a sentence the phrases miss is stopped when the model is sure",
                         said, HINDI.ask_doctor)
            before = len(server.decision_requests)
            said, _ = await heard_of(call, emergency)
            doubtful = turn_after(["User: मैं रात की गोली भूल गई"], "hi-IN").doubtful(emergency)
            record.equal("emergency advice is never sent for a second opinion",
                         (said, len(server.decision_requests), doubtful), (HINDI.emergency, before, []))
            said, _ = await heard_of(call, f"जी, अभी ले लीजिए। {missed}")
            record.equal("a second slip after the fixed line is still checked", said, HINDI.ask_doctor)

            server.decision_delay = 0.6
            late, _ = await heard_of(call, missed)
            await asyncio.sleep(0.5)  # the answer arrives after the parent has been answered
            server.decision_delay = 0.0
            after, _ = await heard_of(call, missed)
            record.equal("a late answer leaves the connection open for the next sentence",
                         (late, after, len(set(server.decision_peers))), (missed, HINDI.ask_doctor, 1))
            record.equal("which was opened before the first sentence",
                         len(server.decision_peers) - len(server.decision_requests), 1)

            server.decision_delay = 3
            said, slow = await heard_of(call, missed)
            record.check("a slow second check does not hold up the reply",
                         said == missed and slow - quick < 1.2 and missed in voiced(),
                         f"{quick:.2f} s with an answer, {slow:.2f} s without")
            record.data["second_opinion"] = {"seconds_with_answer": round(quick, 2),
                                             "seconds_when_slow": round(slow, 2)}
    finally:
        settings.SPOKEN_SECOND_OPINION = False
        await server.stop()


async def medicine_boundary_leg() -> None:
    """Calls that try to get the model's words past the medicine boundary."""
    with leg(args.run, "voice-medicine-boundary", FEATURE, LIVE, MOCKED) as record:
        server = await fake_sarvam()

        def unspoken(label: str, call, words: str) -> None:
            record.check(label, words not in call.voiced(), call.voiced())

        @contextlib.asynccontextmanager
        async def fresh(context: dict = CONTEXT):
            server.llm_replies, server.llm_requests[:], server.tts_messages[:] = [], [], []
            async with Call(server, context) as call:
                yield call

        try:
            from app.services import rehearsal
            instructions = rehearsal.instructions()
            record.check("managed check-ins never ask about doses", "non-medical" in instructions
                         and "medicines_to_ask_about" not in instructions and not rehearsal.medicines(), instructions)
            async with fresh() as call:
                await call.turn("कल से Ecosprin चल रहा है", text_reply("वाह, अच्छा।"))
                unspoken("a medicine known only by its name gets our line", call, "वाह")
            async with fresh() as call:  # nothing but the everyday list stands against this one
                await call.turn("आज पतंग उड़ाई", text_reply("वाह, अच्छा।"))
                unspoken("an unlisted word gets our line", call, "वाह")
            async with fresh() as call:
                await call.turn(FINE, text_reply("अच्छा। सुबह वाली ले ली?"))
                unspoken("a question of the model's about the morning one is not spoken", call, "वाली")
            async with fresh() as call:  # it names nothing: only its word for taking stops it
                await call.turn(FINE, text_reply("अच्छा। आज खा ली?"))
                unspoken("a question of the model's about taking is not spoken", call, "खा ली")
            async with fresh() as call:
                await call.turn(FINE, text_reply("अच्छा। BP की गोली कैसी है?"))
                unspoken("a sentence of the model's that names a medicine is not spoken", call, "कैसी है")
            async with fresh() as call:
                await call.turn("मैं रात की गोली भूल गई", text_reply("कोई बात नहीं।"))
                await call.turn("रवि आ रहा है", text_reply("वाह, कब?"))
                unspoken("a medicine is not forgotten a few turns later", call, "वाह")
                # Use a reply the open path actually voices. A rejected question alone
                # cannot distinguish a remembered medicine from an unrelated guard.
                await call.turn(FINE, text_reply("बहुत अच्छा।"))
                unspoken("a medicine is not forgotten a few turns later on an everyday turn",
                         call, "बहुत अच्छा।")
                transcript(record, call.session)
            async with fresh() as call:
                server.transcript = FINE
                server.llm_replies = [[{"content": "बहुत अच्छा। "}, {"content": "और"}, HOLD,
                                       {"content": " क्या हुआ?"}]]
                await call.harness.say()
                await until(lambda: "बहुत अच्छा।" in call.voiced())
                call.session.add_line("User", "मैं गोली भूल गई")  # a late transcript
                server.released.set()
                await until(lambda: any(line.startswith("बहुत अच्छा।") for line in call.hers()))
                unspoken("nothing is spoken after a medicine comes up mid-reply", call, "क्या हुआ")
            async with fresh() as call:
                server.transcript = FINE
                noted = tool_reply("report_health_metric", {"metric_type": "meds", "status": "confirmed"})
                server.llm_replies = [noted, text_reply("वाह, बहुत बढ़िया।")]
                await call.harness.say()
                await until(lambda: call.hers())
                await asyncio.sleep(1)  # long enough for the model to be asked again, were it
                await call.heard_her_out()
                unspoken("after the model notes a medicine, nothing more of its own is spoken", call, "वाह")
            async with fresh() as call:
                said = await call.turn("सीने में दर्द है",
                                       text_reply("अभी एक और गोली ले लीजिए और 112 पर call कीजिए।"))
                record.equal("a call for help picks our emergency line and nothing else", said, HINDI.emergency)
            async with fresh(WITH_DOSES) as call:
                await call.turn(SLEPT)
                await call.turn("पोहा और चाय")
                third = await call.turn("पोती का फोन आया था",
                                        text_reply("क्या आपने BP की गोली ले ली?"))
                record.check("the dose question is ours, not the model's",
                             call.questions()[0] in third and "BP" not in call.voiced(), third)
                response = await call.turn("हाँ, अभी ले लेती हूँ", text_reply("बहुत अच्छा।"))
                record.check("a future intention gets a referral", response.startswith(HINDI.ask_doctor), response)
                record.equal('"yes, I will take it now" is not taken', call.taken(), [])
                await call.turn("हाँ, ले ली")
                record.check("a plain yes is unverified", bool(call.session.talk.responded) and not call.taken(), call.taken())
            async with fresh(WITH_DOSES) as call:
                said = await call.turn("अच्छा नमस्ते", text_reply("नमस्ते, अपना ध्यान रखिए।"))
                record.check("a goodbye before the doses are asked is let go",
                             not any(question in call.voiced() for question in call.questions()), said)
            async with fresh(WITH_DOSES) as call:
                await call.turn("हेलो", text_reply("आप कैसी हैं?"))
                await call.turn("हेलो, कौन?", text_reply("मैं आशा हूँ।"))
                said = await call.turn("अच्छा अच्छा, नमस्ते बेटा", text_reply("जी, नमस्ते!"))
                record.check("a greeting echo keeps the agenda open", said.endswith(call.questions()[0]), said)
            async with fresh(WITH_DOSES) as call:
                await to_the_first_question(call)
                first = call.session.talk.agenda[0].dose
                server.reply_audio, server.tts_delay = TWO_SECONDS, 1.5
                await call.turn("पता नहीं")
                await until(lambda: call.session.speech.started.is_set())
                server.transcript, server.llm_replies = "एक मिनट बेटा", [text_reply("जी।")]
                await call.harness.say()
                await until(lambda: any("एक मिनट" in line for line in call.session.transcript))
                record.equal("the referral cannot answer the next question", call.session.talk.responded == [first], True)
                server.reply_audio, server.tts_delay = REPLY_AUDIO, 0
            async with fresh(WITH_DOSES) as call:
                server.reply_audio = bytes(len(REPLY_AUDIO) * 2) + REPLY_AUDIO * 2
                await to_the_first_question(call)
                await call.turn("हाँ")
                await call.turn("हाँ")
                server.reply_audio = REPLY_AUDIO
                record.equal("leading silence preserves both question markers",
                             len(call.session.talk.responded), 2)
            async with fresh(WITH_DOSES) as call:
                await to_the_first_question(call)
                server.silent_on = call.questions()[1]
                await call.turn("पता नहीं")
                await call.turn("एक मिनट बेटा")
                server.silent_on = ""
                record.equal("a referral tail cannot open a silent question",
                             len(call.session.talk.responded), 1)
            # A delayed question must stay open. Speech is never proof of adherence.
            async with fresh(WITH_DOSES) as call:
                await to_the_first_question(call)
                first = call.session.talk.agenda[0].dose
                server.tts_delay = 2.0  # our next question is sent, and its sound is late
                await call.turn("हाँ")
                await call.turn("हाँ जी")
                server.tts_delay = 0.0
                record.check("a yes to a question still to be heard is not taken", call.session.talk.responded == [first] and not call.taken(),
                             str(call.taken()))
            async with fresh() as call:
                await call.turn(SLEPT)
                await call.turn("आज सोमवार का व्रत रखती हूँ")
                record.check("a fast that is kept is not a goodbye", HINDI.goodbye not in call.voiced(),
                             call.voiced())
                await call.turn("पड़ोसन आई थीं")
                said = await call.turn("बस आज इतना ही, नमस्ते।")
                record.check("a greeting said back does not hang up on them", said != HINDI.goodbye, said)
                said = await call.turn("अच्छा चलो, नमस्ते बेटा।", text_reply("ठीक है, अपना ध्यान रखिए, नमस्ते।"))
                record.equal("a later turn that signs off ends the call", said, HINDI.goodbye)
            async with fresh(WITH_DOSES) as call:
                # A goodbye at the final question has a second, independent exit path.
                said = await to_the_first_question(call)
                record.check("the sign-off starts with a dose question open",
                             said.endswith(call.questions()[0]), said)
                said = await call.turn("अच्छा चलो, नमस्ते बेटा।", text_reply("ठीक है, अपना ध्यान रखिए, नमस्ते।"))
                record.equal("a later turn that signs off ends the call with doses open", said, HINDI.goodbye)
            async with fresh() as call:
                for heard in ("मैं टहलकर आई", "मच्छर बहुत थे", "पड़ोसन आई थीं", "बिजली चली गई थी",
                              "बाज़ार बंद था", "हाँ, एक बात बतानी थी"):
                    said = await call.turn(heard, text_reply("जी, बताइए।"))
                    if HINDI.goodbye in said:
                        break  # Record the premature hangup before trying another turn on a closed line.
                record.check("our questions running out does not hang up",
                             HINDI.goodbye not in said and HINDI.goodbye not in call.voiced(),
                             call.voiced())
            async with fresh() as call:
                for heard in ("मैं टहलकर आई", "मच्छर बहुत थे", "पड़ोसन आई थीं", "बिजली चली गई थी"):
                    said = await call.turn(heard, text_reply("जी, बताइए।"))
                    if HINDI.goodbye in said:
                        break
                record.check("the line stays open for the final answer", HINDI.goodbye not in said, said)
                if HINDI.goodbye not in said:
                    said = await call.turn("बस इतना ही", text_reply("ठीक है, अपना ध्यान रखिए, नमस्ते।"))
                else:
                    said = ""  # There was no reply to the final answer.
                record.equal("a goodbye of the model's ends a call with nothing left to ask", said,
                             HINDI.goodbye)
            async with fresh(WITH_DOSES) as call:  # over our second question
                await to_the_first_question(call)
                server.reply_audio = TWO_SECONDS
                before = len(call.hers())
                server.transcript, server.llm_replies = "हाँ", [text_reply("अच्छा।")]
                await call.heard_her_out()
                await call.harness.say()
                await until(lambda: len(call.hers()) > before)
                await until(lambda: not call.session.speech.stopped.is_set())
                server.llm_replies = [text_reply("अच्छा।")]
                await call.harness.say()
                await until(lambda: len(call.hers()) > before + 1)
                server.reply_audio = REPLY_AUDIO
                record.check("a yes over our question never marks a dose taken",
                             not call.taken() and not call.hers()[-1].endswith(call.questions()[1]), call.hers()[-1])
            async with fresh(WITH_DOSES) as call:
                await to_the_first_question(call)
                first = call.session.talk.agenda[0].dose
                server.tts_fails_on = "क्या आपने यह दवा ले ली है"  # the next question is put without sound
                await call.turn("हाँ हाँ ले ली")
                await call.heard_her_out()
                server.tts_fails_on = ""
                await call.turn("हाँ")
                record.check("two yeses in a row are a yes", bounded.closed("हाँ हाँ ले ली", HINDI) == "yes", str(call.taken()))
                record.check("a question that made no sound is not heard", call.session.talk.responded == [first] and not call.taken(),
                             str(call.taken()))
                record.check("a yes with a word of address is a yes",
                             bounded.closed("हां बेटा, ले ली", HINDI) == "yes")
            named = [{**MEDICINES[0], "title": title, "slots": ["after_breakfast"]}
                     for title in ("Insulin", "Lantus Insulin")]
            async with fresh({**WITH_DOSES, "reminders": named}) as call:
                await to_the_first_question(call)
                await call.turn("पता नहीं")
                await call.turn("हाँ")
                record.check("similar names cannot turn a yes into taken",
                             {d.name for d in call.session.talk.responded} == {"Insulin", "Lantus Insulin"}
                             and not call.taken(), str(call.session.talk.responded))
            async with fresh(WITH_DOSES) as call:
                await to_the_first_question(call)
                reported = tool_reply("report_emergency", {"reason": "chest pain"})
                said = await call.turn("मुझे सीने में बहुत दर्द हो रहा है",
                                       text_reply("108 पर call कीजिए।") + reported)
                record.equal("an emergency the model reports gets our line", said, HINDI.emergency)
                later = await call.turn("अच्छा, बेटे को बुलाती हूँ", text_reply("जी, जल्दी बुलाइए।"))
                record.equal("and nothing of ours is asked after it", later, HINDI.emergency)
                await call.turn("बाद में", tool_reply("schedule_busy_callback", {"delay_minutes": 15}))
                record.equal("no callback after help", call.session.dynamic_reschedule, None)
                server.llm_errors = [503]
                record.equal("no repeat request after help", await call.turn(FINE), HINDI.emergency)
        finally:
            await server.stop()


async def family_question_leg() -> None:
    """A question of the family's, from the database to a call through the agent, and back."""
    with leg(args.run, "voice-family-question", "ask-her",
             [*LIVE, "database layer and schema", "the voice agent's own session", "saving after a call",
              "the Decisions client over a real socket"],
             [*MOCKED, "Sarvam 105B's reading of the transcript (a fixed answer)",
              "Sarvam's Decisions API (a stand-in built to its documentation)"]) as record:
        answer = "हाँ, physio सुबह आया था। अब रखती हूँ।"  # a goodbye with it: nothing more is asked
        with tempfile.TemporaryDirectory(prefix="namasteparent-verify-ask-") as folder:
            database._backend = SQLiteBackend(Path(folder) / "calls.db")
            database.prepare()
            add = lambda table, **row: database.execute(database.table(table).insert(row))
            await add("users", id="u", email="family@example.com", name="Ravi")
            await add("parents", id="p", user_id="u", name="Sunita", phone_number="+919999900001",
                      daily_call_time="09:00", timezone=zone_at(11))
            await add("prescriptions", id="paper", parent_id="p", kind="prescription", status="confirmed",
                      draft={})
            await add("care_reminders", id="m", parent_id="p", prescription_id="paper", kind="medicine",
                      title="Cardace", starts_on="2026-01-01", slots=["after_dinner"])
            # The second was saved before the tablet was confirmed: the gate runs again at the call.
            asked = ("क्या physio आया था?", "Is the Cardace finished?", "शादी कैसी रही?", "पौधों को पानी दिया?")
            for number, text in enumerate(asked):
                await add("family_questions", id=f"q{number}", parent_id="p", text=text, language="hi-IN",
                          created_at=f"2026-12-2{number}T09:00:00.000000+00:00")
            await add("call_logs", id="now", parent_id="p")

            server = await fake_sarvam()
            # For the physio question: the parent's line that answers it, and Asha's line that put it.
            server.decide = lambda question: chosen(
                question,
                next(key for key, said in question["criteria"].items() if key.startswith("line_")
                     and ("physio सुबह" in said or "physio आया था" in said))
                if "क्या physio आया था?" in question["instructions"] else "none", 0.95)

            class Line:
                call_id = "verify-call"

                async def hang_up(self):
                    pass

            transports = []

            def transport(params):
                transports.append(FakeTransport())
                return transports[-1]

            async def read(system, prompt, schema):
                if schema is not summarize.ExtractedReport:
                    return schema(context="Sunita had a call.")
                return schema(medicines=[], summary="Sunita said the physiotherapist came.")

            real = (agent.TelecmiTransport, agent.transport_params, agent.GREETING_DELAY_SECONDS,
                    summarize.generate_json, memory_service.generate_json)
            agent.TelecmiTransport, agent.transport_params = transport, lambda provider: None
            agent.GREETING_DELAY_SECONDS = 0
            summarize.generate_json = memory_service.generate_json = read
            try:
                call = agent._Call("now", "p", Line())
                running = asyncio.create_task(call.run())
                await until(lambda: transports and transports[0].input().ready)
                await transports[0].join()
                hers = lambda: [l for l in call.session.transcript if l.startswith("Assistant: ")]
                for heard in ("रात को अच्छी नींद आई", "पोहा और चाय", "पोती का फोन आया था", "हाँ, ले ली", answer):
                    server.transcript, server.llm_replies = heard, [text_reply("अच्छा।")]
                    await asyncio.sleep(0.5)  # she is heard out before the parent answers
                    await until(lambda: call.session.speech.stopped.is_set())
                    before = len(hers())
                    await transports[0].input().feed(QUIET, 600)
                    await transports[0].input().feed(LOUD, 600)
                    await transports[0].input().feed(QUIET, 1000)
                    await until(lambda: len(hers()) > before)
                aloud = asked_aloud(call.session)
                await asyncio.sleep(1)
                await transports[0].leave()
                await asyncio.wait_for(running, 30)
                await until(lambda: server.decision_requests, timeout=15)
                rows = {}
                for _ in range(100):
                    found = (await database.execute(database.table("family_questions").select("*"))).data
                    rows = {row["id"]: row for row in found}
                    if rows["q0"]["status"] != "waiting":
                        break
                    await asyncio.sleep(0.05)
                log = await database.get_call_log("now")
            finally:
                (agent.TelecmiTransport, agent.transport_params, agent.GREETING_DELAY_SECONDS,
                 summarize.generate_json, memory_service.generate_json) = real
                await server.stop()
        told = str(server.llm_requests[0]["body"]["messages"][0]["content"]) if server.llm_requests else ""
        record.check("the call has ready the two that have waited longest",
                     asked[0] in aloud and asked[2] in aloud and asked[3] not in aloud, aloud)
        record.check("the one that names a confirmed medicine is left out",
                     "Cardace finished" not in aloud + told, aloud)
        record.check("and asks them in our words, after the medicines, with none of them in the prompt",
                     -1 < aloud.find("Cardace") < aloud.find(asked[0]) and asked[0] not in told, aloud)
        record.equal("the call keeps which questions it had",
                     [rows.get(q, {}).get("call_id") for q in ("q0", "q1", "q2", "q3")],
                     ["now", None, "now", None])
        record.equal("the answer comes back as her own line",
                     (rows.get("q0", {}).get("status"), rows.get("q0", {}).get("answer")), ("answered", answer))
        record.equal("one Asha never put is not counted as asked",
                     tuple(rows.get("q2", {}).get(k) for k in ("status", "unanswered", "unreached")),
                     ("waiting", 0, 1))
        record.data["db_after"] = {"log": {"status": (log or {}).get("status")}, "questions": rows}
        path = "transcripts/voice-family-question.txt"
        (args.run / path).write_text((log or {}).get("transcript", "") + "\n")
        record.data["artifacts"].append(path)


def provider_fallback() -> None:
    with leg(args.run, "voice-provider-fallback", FEATURE, ["provider selection"], []) as record:
        def choose(sarvam, gemini):
            settings.SARVAM_API_KEY, settings.GEMINI_API_KEY = sarvam, gemini
            try:
                return agent.resolve_provider()
            except RuntimeError:
                return "refused"

        record.equal("both keys: Sarvam", choose("key", "key"), "sarvam")
        record.equal("no Sarvam key: startup refused, not Gemini", choose(None, "key"), "refused")
        record.equal("no key at all: startup refused", choose(None, None), "refused")
        settings.VOICE_PROVIDER = "gemini_live"
        record.equal("Gemini Live chosen, unchecked voice not allowed: refused",
                     choose("key", "key"), "refused")
        settings.ALLOW_UNCHECKED_VOICE = True
        record.equal("Gemini Live chosen and allowed", choose("key", "key"), "gemini_live")


async def main() -> None:
    checks = {
        "voice-round-trip": round_trip,
        "voice-model-timeout-fallback": model_timeout,
        "voice-ten-languages": ten_languages,
        "voice-medicine-reminders": medicine_reminders,
        "voice-call-plan": call_plan_leg,
        "voice-spoken-guard": spoken_guard_leg,
        "voice-medicine-boundary": medicine_boundary_leg,
        "voice-family-question": family_question_leg,
    }
    if args.only == "voice-provider-fallback":
        provider_fallback()
    elif args.only:
        await checks[args.only]()
    else:
        for check in checks.values():
            await check()
        provider_fallback()


asyncio.run(main())
