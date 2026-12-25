#!/usr/bin/env python3
"""Hold whole check-in calls with the real Sarvam service. Opt-in: a call costs a few rupees.

    backend/.venv/bin/python scripts/check_calls_live.py              # all ten languages
    backend/.venv/bin/python scripts/check_calls_live.py ta-IN od-IN
    backend/.venv/bin/python scripts/check_calls_live.py --people scripts/demo_people.json --save DIR

It uses SARVAM_API_KEY from the environment or .env. Everything a call does is real except two
things: the phone line is a pair of audio queues, and the parent is invented. Sarvam 105B turns
each English line into a natural reply in their language, and a Bulbul voice speaks it. It then
measures how long the parent waits, and checks the transcript, the note and its translation.

It never dials, never runs in CI, and uses its own temporary database. With --save it also
writes each call, its note in every language and its audio, for the dashboard's demo. After
copying a new recording into the demo, run scripts/rebuild_demo.py.
"""

import argparse
import asyncio
import contextvars
import difflib
import itertools
import json
import math
import os
import re
import statistics
import sys
import tempfile
import time
import wave
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "backend"), str(REPO / "scripts")]
os.environ.setdefault("CRON_SECRET", "unused-by-this-script")  # the settings insist on one

import app.voice  # noqa: E402, F401  (switches the voice library's telemetry off first)
import numpy  # noqa: E402
import pytz  # noqa: E402
from check_languages_live import speak  # noqa: E402
from piopiy.frames.frames import InputAudioRawFrame, StartFrame  # noqa: E402
from piopiy.transports.base_input import BaseInputTransport  # noqa: E402
from piopiy.transports.base_output import BaseOutputTransport  # noqa: E402
from piopiy.transports.base_transport import BaseTransport  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from app import database, languages  # noqa: E402
from app.db.backends import SQLiteBackend  # noqa: E402
from app.schemas import CallLogResponse  # noqa: E402
from app.services import call_notes, llm_json, parent_service, sarvam_translate  # noqa: E402
from app.voice import agent, hangup, prompts  # noqa: E402
from config import settings  # noqa: E402

IN_RATE, OUT_RATE = 16000, 24000
LINES = (
    "I am fine. I slept well at night. I ate two idlis for breakfast this morning.",
    "Yes, I took my tablet after breakfast. But my knee has been hurting a lot since yesterday.",
    "That is all for today. I have to go now. Goodbye.",
)
# A confirmed prescription. The parent never says its name, so only the companion can.
REMINDERS = [{"title": "Amlodipine", "strength": "5 mg", "slots": ["after_breakfast"]}]
# Not the voices the companion uses, so that the two can be told apart.
PARENT_VOICES = {
    "hi-IN": "roopa_hi_narration",
    "bn-IN": "suman_hi_companion",
    "ta-IN": "meenakshi_ta_narration",
    "te-IN": "lavanya_te_narration",
    "mr-IN": "rupali_mr_stories",
    "gu-IN": "pooja_gu_customer",
    "kn-IN": "hamsa_kn_narration",
    "ml-IN": "nimisha_ml_companion",
    "pa-IN": "harpreet_pa_narration",
    "od-IN": "subhashree_or_customer",
}
SCRIPTS = {
    "hi-IN": "\u0900-\u097f",
    "mr-IN": "\u0900-\u097f",
    "bn-IN": "\u0980-\u09ff",
    "pa-IN": "\u0a00-\u0a7f",
    "gu-IN": "\u0a80-\u0aff",
    "od-IN": "\u0b00-\u0b7f",
    "ta-IN": "\u0b80-\u0bff",
    "te-IN": "\u0c00-\u0c7f",
    "kn-IN": "\u0c80-\u0cff",
    "ml-IN": "\u0d00-\u0d7f",
}
# What belongs to one run and not to the recorded call.
RUN_ONLY = {"id", "created_at", "recording_url", "translation", "transcript"}

_current: contextvars.ContextVar["Conversation"] = contextvars.ContextVar("conversation")
_clock = time.perf_counter
_numbers = itertools.count(1)


class Reply(BaseModel):
    # The limit catches a model that has begun to repeat itself.
    reply: str = Field(min_length=2, max_length=300, description="Only the words the parent says")


class Named(BaseModel):
    medicines: list[str] = Field(
        description="Every medicine that is named, spelled in Latin letters"
    )


def named(medicine: str, heard: list[str]) -> bool:
    """Whether it was said. A name written in another script and back is rarely letter perfect."""
    words = [w for name in heard for w in (name, *name.split())]
    return any(
        difflib.SequenceMatcher(None, medicine.lower(), word.lower()).ratio() >= 0.7
        for word in words
    )


def share_in_script(text: str, code: str) -> float:
    letters = [c for c in text if c.isalpha()]
    own = [c for c in letters if re.match(f"[{SCRIPTS[code]}]", c)]
    return len(own) / max(1, len(letters))


class Recording:
    """Both sides of the line, in the order and with the pauses the parent would hear."""

    def __init__(self):
        self.started: float | None = None
        self.held = 0.0  # time this script spent inventing the parent's words
        self.parts: list[tuple[int, numpy.ndarray]] = []
        self._played_to = 0

    def _position(self) -> int:
        return max(0, int((_clock() - self.started - self.held) * OUT_RATE))

    def add(self, pcm: bytes, rate: int) -> None:
        if self.started is None:
            return
        samples = numpy.frombuffer(pcm, dtype="<i2").astype("f4")
        start = self._position()
        if rate == OUT_RATE:
            # Consecutive frames are one piece of speech: no clicks from timer jitter.
            if 0 <= start - self._played_to < OUT_RATE // 10 or start < self._played_to:
                start = self._played_to
            self._played_to = start + len(samples)
        else:
            count = len(samples) * OUT_RATE // rate
            samples = numpy.interp(
                numpy.arange(count) * rate / OUT_RATE, numpy.arange(len(samples)), samples
            )
        self.parts.append((start, samples))

    def write(self, path: Path) -> float:
        """Seconds of audio."""
        length = max(start + len(samples) for start, samples in self.parts)
        mix = numpy.zeros(length, dtype="f4")
        for start, samples in self.parts:
            mix[start : start + len(samples)] += samples
        with wave.open(str(path), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(OUT_RATE)
            file.writeframes(mix.clip(-32768, 32767).astype("<i2").tobytes())
        return length / OUT_RATE


class LineIn(BaseInputTransport):
    ready = False
    pcm = b""
    ended: float | None = None

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self.set_transport_ready(frame)
        self.ready = True

    async def pump(self) -> None:
        """A phone line never stops: silence is sent between the parent's words."""
        size, next_at = IN_RATE // 50 * 2, _clock()
        while True:
            chunk, self.pcm = self.pcm[:size], self.pcm[size:]
            if chunk and not self.pcm:
                self.ended = _clock()
            await self.push_audio_frame(
                InputAudioRawFrame(chunk.ljust(size, b"\0"), IN_RATE, 1)
            )
            next_at += 0.02
            await asyncio.sleep(max(0, next_at - _clock()))


class LineOut(BaseOutputTransport):
    first: float | None = None

    def __init__(self, params, recording: Recording):
        super().__init__(params)
        self._recording = recording

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self.set_transport_ready(frame)

    async def write_audio_frame(self, frame) -> bool:
        if any(frame.audio):
            self.first = self.first or _clock()
            self._recording.add(frame.audio, OUT_RATE)
        await asyncio.sleep(len(frame.audio) / 2 / OUT_RATE)
        return True


class Line(BaseTransport):
    """In place of the phone."""

    def __init__(self, params=None):
        super().__init__()
        conversation = _current.get()
        self._in, self._out = LineIn(params), LineOut(params, conversation.recording)
        for event in ("on_first_participant_joined", "on_participant_disconnected"):
            self._register_event_handler(event)
        conversation.line = self

    def input(self):
        return self._in

    def output(self):
        return self._out

    async def emit(self, event: str) -> None:
        await self._call_event_handler(event, "parent")


class NoPhone:
    """In place of the REST client that ends a call."""

    def __init__(self, token=None):
        self.voice = self

    def hangup(self, **_) -> dict:
        return {}


async def _until(condition, seconds: float) -> bool:
    deadline = _clock() + seconds
    while _clock() < deadline:
        if condition():
            return True
        await asyncio.sleep(0.01)
    return False


class Conversation:
    """One person, one call."""

    def __init__(self, person: dict, call: dict, key: str):
        self.person, self.call, self.key = person, call, key
        self.code = person["language"]
        self.recording = Recording()
        self.line: Line | None = None
        self.session = None
        self.result: dict = {"language": self.code, "greeting_ms": None, "replies_ms": []}

    def local_time(self, ctx: dict, now) -> datetime:
        """The time the call pretends to happen at, for "is lunch due" and the like."""
        zone = pytz.timezone(ctx.get("timezone") or "Asia/Kolkata")
        local = datetime.now(zone)
        if at := self.call.get("at"):
            hour, minute = map(int, at.split(":"))
            local = local.replace(hour=hour, minute=minute)
        return local

    async def _add_rows(self) -> tuple[str, str]:
        user, parent, log = (f"{kind}-{self.key}" for kind in ("user", "parent", "log"))
        add = database.table
        email = f"{self.key}@example.com"
        await database.execute(
            add("users").insert({"id": user, "email": email, "reading_language": self.code})
        )
        about = {k: v for k, v in self.person.items() if k not in ("calls", "id")}
        # One number may belong to one parent only, and each call here has its own.
        about["phone_number"] = f"+9199999{next(_numbers):05d}"
        row = {"daily_call_time": "09:00", "takes_medications": True, **about}
        await database.execute(add("parents").insert({"id": parent, "user_id": user, **row}))
        if memory := self.call.get("memory"):
            await database.execute(
                add("parent_dynamic_memory")
                .update({"rolling_short_term_context": memory})
                .eq("parent_id", parent)
            )
        await self._add_reminders(parent)
        await database.execute(
            add("call_logs").insert({"id": log, "parent_id": parent, "status": "pending"})
        )
        return parent, log

    async def _add_reminders(self, parent: str) -> None:
        """As if the family had confirmed a prescription two days ago."""
        if not (reminders := self.call.get("reminders")):
            return
        paper, start = f"paper-{self.key}", self.local_time({}, None).date() - timedelta(days=2)
        about = {"parent_id": parent, "kind": "prescription", "status": "confirmed"}
        await database.execute(database.table("prescriptions").insert({"id": paper, **about}))
        for index, reminder in enumerate(reminders):
            row = {"id": f"{paper}-{index}", "parent_id": parent, "prescription_id": paper}
            row |= {"kind": "medicine", "starts_on": start.isoformat(), **reminder}
            await database.execute(database.table("care_reminders").insert(row))

    async def _names_said(self) -> list[str]:
        """The companion's own words only: the parent's would prove nothing."""
        lines = [t[11:] for t in self.session.transcript if t.startswith("Assistant:")]
        # It mostly says a name in Latin letters, and those need no model to find.
        latin = re.findall(r"[A-Za-z]{4,}", " ".join(lines[1:]))
        system = (
            "List every medicine named in these lines from a phone call. A name may be written in "
            "an Indian script: spell it in Latin letters. \"Tablet\" or \"medicine\" is not a name."
        )
        return latin + (await llm_json.generate_json(system, "\n".join(lines), Named)).medicines

    async def _words(self, line: str) -> str:
        """The parent's next reply, in their language, saying what `line` says."""
        name = languages.CALL_LANGUAGES[self.code].name
        system = (
            f"You play {self.person['name']}, an elderly parent in India on a phone call. Reply to "
            f"the last thing the caller said, in simple everyday spoken {name}, in {name} script, "
            "in one to three short sentences. Say everything the note says and nothing it does "
            "not. Do not ask questions."
        )
        prompt = "The call so far:\n" + "\n".join(self.session.transcript[-4:])
        prompt += f"\n\nNote of what you say now: {line}"
        try:
            return (await llm_json.generate_json(system, prompt, Reply)).reply
        except llm_json.LLMUnavailable:  # the call being checked is not at fault
            return (await llm_json.generate_json(system, prompt, Reply)).reply

    async def hold(self) -> dict:
        _current.set(self)
        parent, log = await self._add_rows()
        task = asyncio.create_task(
            agent.create_session(log, "agent", "", "", {"parent_id": parent, "log_id": log})
        )
        if not await _until(lambda: (self.line and self.line.input().ready) or task.done(), 30):
            raise RuntimeError("the pipeline did not start")
        line, session = self.line.input(), self.session
        speaker = self.line.output()
        pump = asyncio.create_task(line.pump())
        try:
            self.recording.started = joined = _clock()
            await self.line.emit("on_first_participant_joined")
            if not await _until(lambda: speaker.first, 15):
                raise RuntimeError("no greeting was spoken")
            wait = speaker.first - joined - agent.GREETING_DELAY_SECONDS
            self.result["greeting_ms"] = round(wait * 1000)
            for text in self.call["lines"]:
                await self._listen()
                if task.done():
                    break
                held = _clock()
                words = await self._words(text)
                audio = await speak(words, self.code, PARENT_VOICES[self.code])
                self.recording.held += max(0, _clock() - held)
                speaker.first, line.ended, line.pcm = None, None, audio
                self.recording.add(audio, IN_RATE)
                await _until(lambda: line.ended, 60)
                if await _until(lambda: speaker.first or task.done(), 15) and speaker.first:
                    wait = speaker.first - line.ended
                    self.result["replies_ms"].append(round(wait * 1000))
                else:
                    self.result["replies_ms"].append(None)
            self.result["assistant_hung_up"] = await _until(task.done, 15)
            if not task.done():
                await self.line.emit("on_participant_disconnected")
            await asyncio.wait_for(task, 180)
        finally:
            pump.cancel()
            task.cancel()
        self.result["transcript"] = session.transcript
        return await self._outcome(parent, log)

    async def _listen(self) -> None:
        speech = self.session.speech
        await _until(speech.started.is_set, 3)
        await speech.wait_until_finished(start_grace=0.3, settle=0.8, max_wait=40)

    async def _outcome(self, parent: str, log_id: str) -> dict:
        row = await database.get_call_log(log_id)
        user = f"user-{self.key}"
        saved = await database.get_translations(user, [log_id])
        log = parent_service.to_log_response(parent, row)
        self.result["log"] = log = CallLogResponse.model_validate(log).model_dump(mode="json")
        summary, note = log["summary"] or "", saved.get(log_id) or {}
        said = " ".join(t[11:] for t in self.session.transcript[1:] if t.startswith("Assistant:"))
        heard = sum(t.startswith("User:") for t in self.session.transcript)
        self.result["row"] = row
        self.result["checks"] = {
            "completed": log["status"] == "completed",
            "heard every line": heard >= len(self.call["lines"]),
            "answered every line": all(self.result["replies_ms"]),
            "spoke their language": share_in_script(said, self.code) >= 0.5,
            "note in English": len(summary) >= 20 and share_in_script(summary, self.code) < 0.05,
            "note in their language": share_in_script(note.get("summary", ""), self.code) >= 0.25,
        }
        if reminders := self.call.get("reminders"):
            heard = await self._names_said()
            self.result["checks"]["asked about each medicine by name"] = all(
                named(r["title"], heard) for r in reminders
            )
        return self.result


async def _saved(conversation: Conversation, folder: Path) -> dict:
    """What the demo needs from one call. Every value came from the run."""
    result, call = conversation.result, conversation.call
    seconds = conversation.recording.write(folder / f"{conversation.key}.wav")
    row, translations = result["row"], {}
    for language in languages.READING_LANGUAGES:
        note = await call_notes.requested(f"user-{conversation.key}", row, language)
        translations[language] = {k: note[k] for k in ("summary", "concerns")}
    metrics = await database.execute(
        database.table("parent_daily_metrics")
        .select("mood_score, nutrition_score, medication_score, sleep_score, concerns_count")
        .eq("parent_id", row["parent_id"])
    )
    answers = (row.get("extracted_data") or {}).get("medicine_answers")
    return {
        **({"needs": call["needs"]} if "needs" in call else {}),
        **({"medicine_answers": answers} if answers else {}),
        "key": conversation.key,
        "days_ago": call.get("days_ago", 0),
        "at": call.get("at", "09:00"),
        "seconds": round(seconds),
        "transcript": "\n".join(result["transcript"]),
        "log": {k: v for k, v in result["log"].items() if k not in RUN_ONLY},
        "trend": metrics.data[0] if metrics.data else None,
        "translations": translations,
    }


async def run(people: list[dict], at_once: int, save: Path | None = None, phrases=()) -> list[dict]:
    limit = asyncio.Semaphore(at_once)

    async def one(person: dict, call: dict, key: str) -> dict:
        conversation = Conversation(person, call, key)
        async with limit:
            try:
                result = await conversation.hold()
                if save:
                    result["saved"] = await _saved(conversation, save)
            except Exception as e:
                result = conversation.result | {"error": f"{type(e).__name__}: {e}"[:200]}
        report(key, result)
        return result

    jobs, places = [], []
    for person in people:
        for index, call in enumerate(person["calls"]):
            places.append(person)
            jobs.append(one(person, call, f"{person['id']}-{index + 1}"))
    results = await asyncio.gather(*jobs)
    if save:
        saved = [
            {
                **{k: v for k, v in person.items() if k != "calls"},
                "calls": [r["saved"] for r, p in zip(results, places) if p is person and "saved" in r],
            }
            for person in people
        ]
        spoken = {
            phrase: {
                code: await sarvam_translate.translate(phrase, "en-IN", code)
                for code in languages.CALL_LANGUAGES
            }
            for phrase in phrases
        }
        text = json.dumps({"people": saved, "phrases": spoken}, ensure_ascii=False, indent=1)
        (save / "demo.json").write_text(text + "\n", encoding="utf-8")
    return results


def report(key: str, result: dict) -> None:
    failed = [name for name, passed in result.get("checks", {}).items() if not passed]
    problem = result.get("error") or ", ".join(f"not: {name}" for name in failed)
    print(f"\n{key} ({result['language']}): {problem or 'passed'}")
    print(f"  greeting {result['greeting_ms']} ms, replies {result['replies_ms']} ms")
    for line in result.get("transcript", []):
        print(f"  {line}")
    if log := result.get("log"):
        print(f"  Note: {log['summary']}")
        print(f"  Worries: {log['concerns']}  Medicines: {log['medicine_status']}")


def passed(result: dict) -> bool:
    return "error" not in result and all(result["checks"].values())


def summary(results: list[dict]) -> str:
    replies = sorted(ms for r in results for ms in r["replies_ms"] if ms)
    greetings = [r["greeting_ms"] for r in results if r["greeting_ms"] is not None]
    lines = [f"{sum(map(passed, results))} of {len(results)} calls passed every check."]
    if replies:
        ninetieth = replies[math.ceil(len(replies) * 0.9) - 1]
        lines.append(
            f"Reply starts after the parent stops: median {statistics.median(replies):.0f} ms, "
            f"90% within {ninetieth} ms ({len(replies)} replies)."
        )
    if greetings:
        middle = statistics.median(greetings)
        lines.append(f"Greeting starts: median {middle:.0f} ms ({len(greetings)} calls).")
    return "\n".join(lines)


def replace_the_phone(patch=setattr) -> None:
    """Nothing after this can ring anyone. Tests pass a `patch` that undoes itself."""
    build, local_now = agent.build_sarvam_pipeline, prompts._local_now

    def remember(session, transport):
        _current.get().session = session
        return build(session, transport)

    def pretended(ctx, now):
        conversation = _current.get(None)
        return conversation.local_time(ctx, now) if conversation else local_now(ctx, now)

    patch(agent, "TelecmiTransport", Line)
    patch(agent, "build_sarvam_pipeline", remember)
    patch(hangup, "RestClient", NoPhone)
    patch(prompts, "_local_now", pretended)
    patch(settings, "PIOPIY_API_TOKEN", None)
    patch(settings, "VOICE_PROVIDER", "sarvam")
    patch(settings, "GEMINI_API_KEY", None)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("codes", nargs="*", metavar="code", help="e.g. ta-IN; default: all ten")
    parser.add_argument("--people", type=Path, help="invented people and what they say, as JSON")
    parser.add_argument("--save", type=Path, help="folder for the demo's data, outside the repository")
    parser.add_argument("--at-once", type=int, default=4, help="calls held at the same time")
    args = parser.parse_args()
    if unknown := [c for c in args.codes if c not in languages.CALL_LANGUAGES]:
        parser.error(f"not a call language: {', '.join(unknown)}")
    if not settings.SARVAM_API_KEY:
        sys.exit("Set SARVAM_API_KEY in the environment or .env first.")
    if args.save:
        if args.save.resolve().is_relative_to(REPO):
            sys.exit("Choose a folder outside the repository, and look at the result first.")
        args.save.mkdir(parents=True, exist_ok=True)

    phrases = ()
    if args.people:
        cast = json.loads(args.people.read_text(encoding="utf-8"))
        people, phrases = cast["people"], cast.get("phrases", ())
    else:
        people = [
            {
                "id": code[:2],
                "name": "Sunita",
                "child_name": "Ravi",
                "language": code,
                "calls": [{"at": "10:15", "lines": LINES, "reminders": REMINDERS}],
            }
            for code in args.codes or languages.CALL_LANGUAGES
        ]
    replace_the_phone()
    with tempfile.TemporaryDirectory(prefix="namasteparent-calls-") as folder:
        database._backend = SQLiteBackend(Path(folder) / "calls.db")
        database.prepare()
        results = asyncio.run(run(people, args.at_once, args.save, phrases))
    print(f"\n{summary(results)}")
    sys.exit(0 if all(map(passed, results)) else 1)


if __name__ == "__main__":
    main()
