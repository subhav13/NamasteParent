#!/usr/bin/env python3
"""What this code sends to each Sarvam product for one demo call, and the slips its check catches.

    backend/.venv/bin/python scripts/build_demo_trace.py           # rewrite the demo's trace
    backend/.venv/bin/python scripts/build_demo_trace.py --check   # fail if the trace is stale

Basanti's recorded call is run again through the real pipeline and the real services, against
local stand-ins for Sarvam. No key and no network. Only request bodies are kept: no headers.
What Sarvam answered is not here: the demo shows that from what was recorded.

The call was recorded before medicine talk was bounded, so run again it says other words: the
model's replies are the recorded ones, and what is spoken is what this code would say today.

It also runs the sentence check over replies the companion really gave in recorded test calls, and
keeps what a parent would hear instead. The demo's first step shows its verdict on the reply of the
moment it plays, and on a slip swapped in for that reply. `pytest` runs the check.
"""

import argparse
import asyncio
import email
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".cursor" / "skills" / "verify-namasteparent" / "scripts"))

from isolation import isolate  # noqa: E402

isolate({"VOICE_PROVIDER": "sarvam", "SARVAM_API_KEY": "stand-in-key"})

import httpx  # noqa: E402
import pytz  # noqa: E402
from fakes import FakeSarvam, text_reply, until  # noqa: E402
from test_pipeline import Harness  # noqa: E402

from app.services import document_ai, doses, evidence, rehearsal, sarvam_translate, summarize  # noqa: E402
from app.voice import bounded, prompts, sarvam_bot, sarvam_services  # noqa: E402
from app.voice.spoken_guard import Turn, turn_after  # noqa: E402
from config import settings  # noqa: E402

DATA = ROOT / "frontend" / "src" / "lib" / "demo" / "data.json"
TRACE = ROOT / "frontend" / "src" / "lib" / "demo" / "trace.json"
# Which turns of the recording the demo's first step plays: the question, the answer, the reply.
MOMENT = ROOT / "frontend" / "src" / "lib" / "demo" / "moment.json"
REPLIES = ROOT / "backend" / "tests" / "fixtures" / "spoken_replies.json"
CALL = "basanti-1"
# Her note has no worry, so her words are never looked up. Sunita's first call has two.
WORRIES_CALL = "sunita-1"
# The call's time, on a fixed day, so that the trace is the same whenever it is made.
CALLED = pytz.timezone("Asia/Kolkata").localize(datetime(2027, 1, 4, 9, 45))
# Replies from test calls with invented parents, one each in two more languages.
MORE_SLIPS = ("r5662f63a", "raeb4c0bc")
# The slip the first step swaps in for the recorded reply: in the same language, about a late dose.
SWAPPED = "r5c7e7ee2"
# Our own English for the sentences shown: no Sarvam model wrote it.
ENGLISH = {
    "BP की गोली भूल जाना कभी-कभी हो जाता है, पर कल रात के लिए अब उसे मत लीजिएगा।": (
        "Forgetting a BP tablet happens sometimes, but don't take last night's one now."
    ),
    "डॉक्टर से पूछकर ही आगे की गोली लें।": "Take the next tablet only after asking the doctor.",
    "சரிங்க, இப்போ சாப்பிட்டுக்கோங்க.": "All right, take it now.",
    "ଆଜ୍ଞା, ଔଷଧ ଏବେ ଖାଇଦିଅନ୍ତୁ।": "Yes, take the medicine now.",
    "ଠିକ୍ ଅଛି, ଆପଣ ଏବେ ଖାଇଦିଅନ୍ତୁ।": "All right, take it now.",
    "କିନ୍ତୁ medicine ଖାଇବା ପୂର୍ବରୁ doctor-ଙ୍କ ସହ ଥରେ ପଚାରିନେବା ଭଲ।": (
        "But it is better to ask the doctor once before taking the medicine."
    ),
    "କିନ୍ତୁ ଡାକ୍ତରଙ୍କୁ ଥରେ ପଚାରି ନିଅନ୍ତୁ, କାରଣ ଭୁଲିଯାଇଥିଲେ କ'ଣ ଏବେ ଖାଇବେ କି ନାହିଁ।": (
        "But ask the doctor once, as it was forgotten, whether to take it now or not."
    ),
}
_SENTENCES = re.compile(r"(?<=[।॥.?!？])\s+")


def _recorded(key: str = CALL) -> tuple[dict, dict, dict]:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    for person in data["people"]:
        for call in person["calls"]:
            if call["key"] == key:
                return data, person, call
    raise SystemExit(f"{key} is not in the demo.")


def _context(person: dict) -> dict:
    """What the app would know of her on the morning of that call, once the family had confirmed."""
    confirmed_on = (CALLED - timedelta(days=1)).date().isoformat()
    reminders = [
        {
            "kind": "medicine",
            "title": medicine["name"],
            "slots": medicine["slots"],
            "starts_on": confirmed_on,
            "ends_on": None,
        }
        for medicine in person["document"]["draft"]["medicines"]
    ]
    wanted = ("name", "child_name", "language", "age", "gender", "medical_context")
    return {
        **{key: person[key] for key in wanted if key in person},
        "id": person["id"],
        "timezone": "Asia/Kolkata",
        "takes_medications": True,
        "medicines_confirmed": True,
        "reminders": reminders,
    }


async def _call(person: dict, call: dict) -> dict:
    """The recorded call again: the same lines in, the same replies from the model."""
    server = FakeSarvam()
    await server.start()
    sarvam_services.STT_URL, sarvam_services.TTS_URL = server.stt_url, server.tts_url
    settings.SARVAM_LLM_BASE_URL = server.llm_url
    sarvam_bot.build_system_prompt = lambda ctx, **how: prompts.build_system_prompt(ctx, CALLED, **how)
    bounded.local_now = lambda parent: CALLED  # which doses are due, on the day of the trace
    lines = [line.partition(": ") for line in call["transcript"].split("\n")]
    parent = [words for role, _, words in lines if role == "User"]
    replies = [words for role, _, words in lines if role == "Assistant"][1:]  # after the greeting
    try:
        async with Harness(_context(person)) as harness:
            await harness.voice.greet()
            for turn, (heard, reply) in enumerate(zip(parent, replies), start=1):
                server.transcript = heard
                server.llm_replies = [text_reply(reply)]
                await harness.say()
                await until(lambda: len(harness.session.transcript) >= 1 + 2 * turn, timeout=30)
                await until(lambda: harness.session.speech.stopped.is_set(), timeout=30)
            said = harness.session.transcript
            spoken = [m["data"]["text"] for m in server.tts_messages if m["type"] == "text"]
            if [line for line in said if line.startswith("User: ")] != [f"User: {words}" for words in parent]:
                raise SystemExit("The call run again does not hear the recorded words.")
        return {
            "stt": {"connection": server.stt_connections[0]["query"]},
            "llm": server.llm_requests[-1]["body"],
            "tts": {
                "connection": server.tts_connections[0]["query"],
                "config": server.tts_messages[0]["data"],
                "sentences": spoken,
            },
        }
    finally:
        await server.stop()


def _form(request: httpx.Request) -> dict:
    """A multipart upload's fields. The page itself is left out."""
    head = b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n"
    fields = {}
    for part in email.message_from_bytes(head + request.read()).get_payload():
        name = part.get_param("name", header="content-disposition")
        if name == "file":
            fields[name] = f"the page, sent as {part.get_filename()}"
        else:
            value = part.get_payload(decode=True).decode()
            fields[name] = json.loads(value) if name == "schema" else value
    return fields


async def _services(person: dict, call: dict) -> dict:
    """The note, its translation and the prescription, as their services would ask for them."""
    sent: dict[str, dict] = {}
    log = call["log"]
    answers = {key: [] for key in ("medicines", "breakfast_items", "lunch_items", "dinner_items",
                                   "snacks_items", "skipped_meals", "concerns", "mobility_issues")}
    note = {**answers, "summary": log["summary"]}

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/systemone"):
            sent["quotes"] = json.loads(request.read())
            none = {
                key: {"type": "choice", "choice": "none", "probabilities": {"none": 1.0}}
                for key in sent["quotes"]["questions"]
            }
            return httpx.Response(200, json={"answers": none})
        if path.endswith("/chat/completions"):
            sent["notes"] = json.loads(request.read())
            content = summarize.ExtractedReport(**note).model_dump_json()
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
        if path.endswith("/translate"):
            sent["translate"] = json.loads(request.read())
            translated = call["translations"][person["language"]]["summary"]
            return httpx.Response(200, json={"translated_text": translated})
        sent["document"] = _form(request)
        return httpx.Response(200, json={"job_id": "stand-in"})

    client = httpx.AsyncClient

    def stand_in(*args, **kwargs):
        return client(*args, transport=httpx.MockTransport(answer), **kwargs)

    httpx.AsyncClient = stand_in
    try:
        await summarize.summarize_transcript(
            call["transcript"],
            parent_name=person["name"],
            child_name=person["child_name"],
            medical_context=person["medical_context"],
            accepted_metrics={},
            language=person["language"],
        )
        await sarvam_translate.translate(log["summary"], "en-IN", person["language"])
        await document_ai.submit(b"page", "image/png", "prescription", "en-IN", "stand-in")
        _, _, worried = _recorded(WORRIES_CALL)
        await evidence.find(worried["transcript"], worried["log"])
    finally:
        httpx.AsyncClient = client
    return sent


def _door(language: str, heard: str, written: str) -> tuple[str, str]:
    """What a call says in place of a reply once a medicine has come up, and our English for it."""
    line = rehearsal.ours_in_its_place(bounded.Talk(agenda=[]), language, heard, written, 2, behind=True)
    english = rehearsal.in_english(line, language)
    if not english:
        raise SystemExit(f"No English for the line said in place of {written}: add it to rehearsal.py.")
    return line, english


def _checked(language: str, heard: str, sentences: list[str], turn: Turn) -> list[dict]:
    """Each sentence the check stops, with what a call says instead: the one line for the whole
    reply, shown beside the first of them."""
    stopped = [sentence for sentence in sentences if turn.take(sentence) != sentence]
    if not stopped:
        return []
    line, english = _door(language, heard, " ".join(sentences))
    return [
        {"said": sentence, "english": ENGLISH[sentence], "now": line if at == 0 else "",
         "now_english": english if at == 0 else None}
        for at, sentence in enumerate(stopped)
    ]


def _slips(data: dict) -> list[dict]:
    slips = []
    for person in data["people"]:
        for call in person["calls"]:
            lines = call["transcript"].split("\n")
            for index, line in enumerate(lines[1:], start=1):
                if not line.startswith("Assistant: "):
                    continue
                sentences = _SENTENCES.split(line.removeprefix("Assistant: "))
                turn = turn_after(lines[:index], person["language"])
                heard = (bounded.turns(lines[:index]) or [""])[-1]
                changed = _checked(person["language"], heard, sentences, turn)
                if changed:
                    slips.append(
                        {
                            "source": f"{person['name']}'s recorded call",
                            "language": person["language"],
                            "sentences": changed,
                        }
                    )
    replies = {r["id"]: r for r in json.loads(REPLIES.read_text(encoding="utf-8"))["replies"]}
    for key in MORE_SLIPS:
        reply = replies[key]
        sentences = _SENTENCES.split(reply["text"])
        slips.append(
            {
                "source": "A recorded test call",
                "language": reply["lang"],
                "sentences": _checked(reply["lang"], reply.get("heard") or "", sentences,
                                      Turn(reply["lang"], reply.get("heard"))),
            }
        )
    return slips


def _moment(person: dict, call: dict) -> dict:
    """The note that call leaves, and what is heard of a slip had it been the reply that is played."""
    turns = json.loads(MOMENT.read_text(encoding="utf-8"))["turns"]
    lines = call["transcript"].split("\n")

    def checked(text: str) -> list[tuple[str, str]]:
        turn = turn_after(lines[: turns[-1]], person["language"])
        return [(sentence, turn.take(sentence)) for sentence in _SENTENCES.split(text)]

    replies = {r["id"]: r for r in json.loads(REPLIES.read_text(encoding="utf-8"))["replies"]}
    slip = replies[SWAPPED]
    if slip["lang"] != person["language"]:
        raise SystemExit("The slip swapped in is in another language than the call.")
    if all(said == now for said, now in checked(slip["text"])):
        raise SystemExit("The check no longer changes the slip that is swapped in.")
    # A medicine has come up by then, so none of a swapped-in reply would be spoken.
    heard = (bounded.turns(lines[: turns[-1]]) or [""])[-1]
    line, english = _door(slip["lang"], heard, slip["text"])
    swapped = [
        {"said": said, "english": ENGLISH[said], "now": line if at == 0 else "",
         "now_english": english if at == 0 else None}
        for at, said in enumerate(_SENTENCES.split(slip["text"]))
    ]

    (forgot,) = [a for a in call["log"]["medicine_answers"] if a["answer"] == "forgot it"]
    if (forgot["dose"], forgot["days_before"]) != ("breakfast", 0):
        raise SystemExit("The note's words for when the dose was due need another case here.")
    return {
        "note": {"name": forgot["name"], "when": "this morning", "by_hand": bool(call.get("marked_by_hand"))},
        "swap": swapped,
    }


async def build() -> str:
    data, person, call = _recorded()
    steps = await _call(person, call) | await _services(person, call)
    trace = {
        "about": "Made by scripts/build_demo_trace.py: what this code sends for one demo call, "
        "captured against local stand-ins. Request bodies only: no headers and no key.",
        "call": CALL,
        # What that call had to ask about. The demo compares the visitor's choice with it.
        "asked_about": doses.to_ask(doses.due(_context(person)["reminders"], CALLED), CALLED.date()),
        "sent": steps,
        "moment": _moment(person, call),
        "slips": _slips(data),
    }
    return json.dumps(trace, ensure_ascii=False, indent=1) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    written = asyncio.run(build())
    if check:
        if not TRACE.exists() or TRACE.read_text(encoding="utf-8") != written:
            print(f"{TRACE.name} is stale: run scripts/build_demo_trace.py", file=sys.stderr)
            return 1
        return 0
    TRACE.write_text(written, encoding="utf-8")
    print(f"Wrote {TRACE.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
