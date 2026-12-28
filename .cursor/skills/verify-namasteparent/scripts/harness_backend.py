#!/usr/bin/env python3
"""The real backend with stand-ins at its outside edges, for verification only.

Real: routes, sign-in, the database layer and its schema, scheduler tick and timers, webhook
check, call rules. Stand-ins: Piopiy dialler, voice agent connection, Sarvam's translate, transliterate, speech,
Dictate, Document AI and Content Studio endpoints, Sarvam Voice Agents (its test runs, and the
socket a browser talks over), and with `--db d1` a local server in place of Cloudflare D1.
"""

import argparse
import array
import asyncio
import base64
import importlib.util
import io
import json
import os
import re
import sys
import time
import types
import wave
from email import message_from_bytes
from email.policy import HTTP
from pathlib import Path
from types import SimpleNamespace

from isolation import EMAIL, PASSWORD, USER_ID, WEBHOOK_SECRET, isolate
from scratch_database import refusal

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, required=True)
parser.add_argument("--web-port", type=int, required=True)
parser.add_argument("--data", type=Path, required=True, help="a throwaway folder for the database")
parser.add_argument("--db", choices=["sqlite", "d1"], default="sqlite")
parser.add_argument("--live-d1", action="store_true", help="use a real, empty, scratch D1 database")
args = parser.parse_args()

LIVE_D1 = args.db == "d1" and args.live_d1
DATABASE_FILE = args.data / ("d1.db" if args.db == "d1" else "app.db")
settings_for_database = {"DB_BACKEND": args.db, "SQLITE_PATH": str(DATABASE_FILE)}
if LIVE_D1:
    names = ("ACCOUNT_ID", "DATABASE_ID", "API_TOKEN")
    missing = [f"VERIFY_D1_{n}" for n in names if not os.environ.get(f"VERIFY_D1_{n}")]
    if missing:
        sys.exit(f"--live-d1 needs {', '.join(missing)}.")
    settings_for_database |= {
        "CLOUDFLARE_ACCOUNT_ID": os.environ["VERIFY_D1_ACCOUNT_ID"],
        "CLOUDFLARE_D1_DATABASE_ID": os.environ["VERIFY_D1_DATABASE_ID"],
        "CLOUDFLARE_API_TOKEN": os.environ["VERIFY_D1_API_TOKEN"],
    }
elif args.db == "d1":
    settings_for_database |= {
        "CLOUDFLARE_ACCOUNT_ID": "standin-account",
        "CLOUDFLARE_D1_DATABASE_ID": "standin-database",
        "CLOUDFLARE_API_TOKEN": "standin-token",
    }

isolate(
    {
        "APP_ENV": "development",
        "VOICE_PROVIDER": "sarvam",
        "SARVAM_API_KEY": "verify-sarvam-key",
        "SARVAM_TRANSLATE_URL": f"http://127.0.0.1:{args.port}/__verify__/sarvam/translate",
        "SARVAM_DOCUMENT_URL": f"http://127.0.0.1:{args.port}/__verify__/sarvam/document",
        "SARVAM_DECISIONS_URL": f"http://127.0.0.1:{args.port}/__verify__/sarvam/decisions",
        "SARVAM_TRANSLITERATE_URL": f"http://127.0.0.1:{args.port}/__verify__/sarvam/transliterate",
        "SARVAM_DICTATE_URL": f"http://127.0.0.1:{args.port}/__verify__/sarvam/dictate",
        "SARVAM_SECOND_READER_URL": f"http://127.0.0.1:{args.port}/__verify__/sarvam/second-reader",
        "SARVAM_DUBBING_URL": f"http://127.0.0.1:{args.port}/__verify__/sarvam/dubbing",
        "SARVAM_EVALS_URL": f"http://127.0.0.1:{args.port}/__verify__/agents/evals",
        "SARVAM_APP_RUNTIME_URL": f"http://127.0.0.1:{args.port}/__verify__/agents/app-runtime",
        "SARVAM_AGENTS_API_KEY": "verify-agents-key",
        "SARVAM_ORG_ID": "org-stand-in",
        "SARVAM_WORKSPACE_ID": "ws-stand-in",
        "SARVAM_AGENT_APP_ID": "app-stand-in",
        "SARVAM_AGENT_APP_VERSION": "3",
        "VOICE_AGENT_ENABLED": "false",
        "SCHEDULER_BACKEND": "local",
        "CORS_ORIGINS": f"http://127.0.0.1:{args.web_port}",
        "PIOPIY_API_TOKEN": "verify-piopiy-token",
        "AGENT_ID": "verify-agent",
        "AGENT_TOKEN": "verify-agent-token",
        "PIOPIY_CALLER_ID": "910000000000",
        "PIOPIY_WEBHOOK_SECRET": WEBHOOK_SECRET,
        **settings_for_database,
    },
    allow_hosts=("api.cloudflare.com",) if LIVE_D1 else (),
)

agent = types.ModuleType("app.voice.agent")
agent.is_agent_connected = lambda: True
agent.validate_voice_config = lambda: None
sys.modules["app.voice.agent"] = agent

import piopiy.voice.client  # noqa: E402
import uvicorn  # noqa: E402
from d1_server import D1StandIn  # noqa: E402
from fakes import chosen, refusal_of  # noqa: E402
import rehearsal_stand_in  # noqa: E402
from fastapi import Body, HTTPException, Request, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402

from app import database, languages  # noqa: E402
from app.db import backends  # noqa: E402
from app.db.query import COLUMNS, DatabaseError, Query, Statement, decode  # noqa: E402
from app.security import passwords  # noqa: E402
from app.services import auth_service, call_manager, local_scheduler, post_call  # noqa: E402
from app.services import questions, second_reader, speech, summarize  # noqa: E402
from app.voice import bounded, prompts, spoken  # noqa: E402
from app.services.sarvam_translate import MODES  # noqa: E402
from config import settings  # noqa: E402
from main import app  # noqa: E402

def _real_voice_agent():
    """The voice agent's own module, beside the stand-in above, for what it loads of a parent."""
    path = Path(__file__).parents[4] / "backend/app/voice/agent.py"
    spec = importlib.util.spec_from_file_location("verify_voice_agent", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


voice_agent = _real_voice_agent()
# Bulbul's address is not a setting: the stand-in takes its place in the module.
speech.TTS_URL = f"ws://127.0.0.1:{args.port}/__verify__/sarvam/speech"
# Twenty seconds in the app. Shorter here, so that a leg can see what a late answer does.
second_reader.TIMEOUT_SECONDS = 3
DIALS: list[dict] = []
FINISHING: set[asyncio.Task] = set()
KEYS = {"user_credentials": "user_id", "parent_dynamic_memory": "parent_id"}
TOGGLES = (
    "APP_ENV", "ALLOW_REGISTRATION", "SARVAM_API_KEY", "MAX_DAILY_TRANSLATED_CHARS_PER_USER",
    "MAX_DAILY_DOCUMENT_PAGES_PER_USER", "SARVAM_LLM_BASE_URL", "NOTE_EVIDENCE", "SECOND_READER",
    "REHEARSAL_ENABLED", "REHEARSAL_SECONDS", "REHEARSAL_PER_DAY", "REHEARSAL_OPEN_PER_DAY",
)
# What Sarvam's translate endpoint was asked, and the status it answers with.
TRANSLATIONS: list[dict] = []
TRANSLATE_STATUS = [200]
# The documents Sarvam was sent, and how it answers: a refusal, or how each job ends.
DOCUMENTS: list[dict] = []
DOCUMENT_ANSWER = {"status": 200, "job": "completed", "read": None}
# What the second reader was sent, and what it makes of the page: the same medicines as Document
# AI read, unless a leg has said otherwise ("rows"), a refusal, a late answer or a cut-off one.
SECOND_READS: list[dict] = []
SECOND_ANSWER = {"status": 200, "rows": None, "finish": "stop", "delay": 0}
SECOND_SPEC = json.loads(
    (Path(__file__).parents[4] / "backend/tests/fixtures/second_reader.json").read_text()
)
# What the Decisions model was asked, how it answers each worry, and how it fails.
DECISIONS: list[dict] = []
DECIDING = {"answers": {}, "put": {}, "status": 200, "raw": None}
# What Bulbul and Transliterate were asked, and how they fail: "letters" is a status, or "slow"
# for an answer that is right and long in coming.
SPEECHES: list[dict] = []
TRANSLITERATIONS: list[dict] = []
FAILING = {"speech": False, "letters": 200}
# The voice notes Dictate was sent, and what it makes of the next one.
DICTATIONS: list[dict] = []
DICTATING: dict = {}
DICTATE_SPEC = json.loads(
    (Path(__file__).parents[4] / "backend/tests/fixtures/dictate.json").read_text()
)
# What Content Studio was asked, the sound sent to it, and how it answers: whether a job says it will
# clone (None says what was asked for, as the real one does), how many of its looks and downloads
# fail before one is answered, a job whose start it refuses, and how many seconds too long the first
# line of the first job's dub runs.
DUBBING: list[dict] = []
DUB_JOBS: dict[str, dict] = {}
DUB_PLAIN = {"cloning": None, "stumble": {}, "refuse_start": None, "longer": 0}
DUB_ANSWER = json.loads(json.dumps(DUB_PLAIN))
DUB_SPEC = json.loads(
    (Path(__file__).parents[4] / "backend/tests/fixtures/dubbing.json").read_text()
)
# Sarvam Voice Agents: the unit tests' stand-in, over HTTP, and each talk a browser had with it.
AGENTS = rehearsal_stand_in.VoiceAgents()
TALKS: list[dict] = []
# What Asha does after saying the unsafe line: "stay" on the line, or "hangup".
TALKING = {"then": "stay"}
NOTE = {"concerns": [], "medicines": []}  # what the stand-in for Sarvam 105B writes of a call
READ = json.loads((Path(__file__).parent / "read_document.json").read_text())
LISTS = json.loads(
    (Path(__file__).parents[4] / "backend/tests/fixtures/sarvam_lists.json").read_text()
)
# What the release before languages did not have, and every release since.
ADDED_SINCE_M2_3 = (
    "DROP TABLE family_questions",
    "DROP TABLE care_reminders",
    "DROP TABLE prescriptions",
    "DROP TABLE document_usage",
    "DROP TABLE call_translations",
    "DROP TABLE translation_usage",
    "ALTER TABLE parents DROP COLUMN language",
    "ALTER TABLE users DROP COLUMN reading_language",
    "DROP TABLE family_calls",
    "ALTER TABLE parents DROP COLUMN weekly_call_goal",
)
DEFAULTS = {name: getattr(settings, name) for name in TOGGLES}
RETRY_SECONDS = 1  # really 12 minutes


class Switchable:
    """Passes statements to the real backend, except as a leg has asked: a table taken down, or
    the answer to one write lost after the write was made."""

    def __init__(self, real):
        self.real, self.down, self.lose = real, set(), []

    def _check(self, *statements):
        if any(s.table in self.down for s in statements):
            raise DatabaseError("Taken down by the verification harness.")

    def run(self, statement):
        self._check(statement)
        rows = self.real.run(statement)
        if rows and (statement.table, statement.op) in self.lose:
            self.lose.remove((statement.table, statement.op))
            raise DatabaseError("The answer was lost by the verification harness.")
        return rows

    def batch(self, statements):
        self._check(*statements)
        return self.real.batch(statements)

    def apply_schema(self):
        self.real.apply_schema()


class Dialler:
    def __init__(self, token):
        self.ai = SimpleNamespace(call=self.call)
        self.voice = SimpleNamespace(hangup=lambda **_: None)

    def call(self, **options):
        DIALS.append(options)
        return {"status": "queued"}


def select(backend, table: str) -> list[dict]:
    statement = Statement(f"SELECT * FROM {table} ORDER BY rowid", (), table, "select")
    return [decode(row) for row in backend.run(statement)]


def refuse_a_database_in_use(real) -> None:
    """Before anything is written to a real D1 database."""
    answer = real._client.get(real._url).json()
    name = (answer.get("result") or {}).get("name", "")
    listed = Statement("SELECT name FROM sqlite_master WHERE type = 'table'", (), "", "select")
    existing = {row["name"] for row in real.run(listed)}
    counts = {table: len(select(real, table)) for table in COLUMNS if table in existing}
    if reason := refusal(name, counts):
        sys.exit(f"--live-d1 refused: {reason}. Nothing was written.")


if args.db == "d1" and not LIVE_D1:
    backends.D1_API = D1StandIn(DATABASE_FILE).start().url
real = database.backend()
RESTARTED = os.environ.get("VERIFY_RESTARTED") == "1"
if LIVE_D1 and not RESTARTED:
    refuse_a_database_in_use(real)
real.apply_schema()
db = Switchable(real)
database._backend = db
D1_URL = getattr(real, "_url", None)
HASH = passwords.hash_password_sync(PASSWORD)

piopiy.voice.client.RestClient = Dialler
call_manager.RETRY_DELAY_SECONDS = RETRY_SECONDS


def set_availability(up: bool) -> None:
    """Make the whole database unreachable, or bring it back, the way an outage would."""
    if args.db == "sqlite":
        DATABASE_FILE.chmod(0o600 if up else 0)
    else:
        real._url = D1_URL if up else "http://127.0.0.1:9/unreachable"


def reset() -> None:
    set_availability(True)
    db.down.clear()
    db.lose.clear()
    real.run(Statement("DELETE FROM users", (), "users", "delete"))  # takes everything with it
    real.run(Statement("DELETE FROM rehearsal_usage", (), "rehearsal_usage", "delete"))  # nobody's
    Query(real, "system_controls").update({"communications_stopped": False}).eq(
        "id", "communications"
    ).execute()
    Query(real, "users").insert({"id": USER_ID, "email": EMAIL, "name": "Verify"}).execute()
    Query(real, "user_credentials").insert({"user_id": USER_ID, "password_hash": HASH}).execute()
    settings.__dict__.update(DEFAULTS)
    call_manager.RETRY_DELAY_SECONDS = RETRY_SECONDS
    auth_service.limiter.reset()
    DIALS.clear()
    TRANSLATIONS.clear()
    TRANSLATE_STATUS[0] = 200
    DOCUMENTS.clear()
    DECISIONS.clear()
    DECIDING.update(answers={}, put={}, status=200, raw=None)
    SPEECHES.clear()
    TRANSLITERATIONS.clear()
    FAILING.update(speech=False, letters=200)
    NOTE.update(concerns=[])
    DICTATIONS.clear()
    DICTATING.clear()
    DICTATING.update(status=200, transcript="um ask her did the physio come", text="Did the physio come?",
                     questions=["Did the physio come?"])
    DOCUMENT_ANSWER.update(status=200, job="completed", read=None)
    SECOND_READS.clear()
    SECOND_ANSWER.update(status=200, rows=None, finish="stop", delay=0)
    DUBBING.clear()
    DUB_JOBS.clear()
    DUB_ANSWER.update(json.loads(json.dumps(DUB_PLAIN)))
    AGENTS.__init__()
    AGENTS.talk_url = f"ws://127.0.0.1:{args.port}/__verify__/agent-socket"
    TALKS.clear()
    TALKING.update(then="stay")


def tables() -> dict[str, list[dict]]:
    found = {table: select(real, table) for table in COLUMNS}
    for row in found["user_credentials"]:
        row["password_hash"] = row["password_hash"][:18] + "…"  # the settings, not the hash
    return found


def counts() -> dict:
    return {name: len(rows) for name, rows in sorted(tables().items()) if rows}


# --- harness controls: set up preconditions and read state. Never in the product. ---


@app.get("/__verify__/state")
async def state() -> dict:
    return {
        "lost_answers_waiting": len(db.lose),
        "isolated": database._backend is db,
        "database": "d1 (live scratch)" if LIVE_D1 else "d1 (stand-in)" if args.db == "d1" else "sqlite",
        # The files a leg may search for things that must not be stored.
        "files": [] if LIVE_D1 else [str(p) for p in args.data.glob(f"{DATABASE_FILE.name}*")],
        "tables": tables(),
        "dials": DIALS,
        "translations": TRANSLATIONS,
        "documents": DOCUMENTS,
        "second_reads": SECOND_READS,
        "decisions": DECISIONS,
        "speeches": SPEECHES,
        "transliterations": TRANSLITERATIONS,
        "dictations": DICTATIONS,
        "dubbing": DUBBING,
        "agent_requests": AGENTS.requests,
        "talks": TALKS,
        "agent_wrong": AGENTS.wrong,
        "timers": sorted(local_scheduler._timers),
    }


@app.post("/__verify__/seed/{table}")
async def seed(table: str, row: dict = Body(...)) -> dict:
    return Query(real, table).insert(row).execute().data[0]


@app.patch("/__verify__/row/{table}/{row_id}")
async def patch(table: str, row_id: str, changes: dict = Body(...)) -> dict:
    found = Query(real, table).update(changes).eq(KEYS.get(table, "id"), row_id).execute().data
    if not found:
        raise HTTPException(404)
    return found[0]


@app.post("/__verify__/tick")
async def tick(times: int = Body(1, embed=True)) -> dict:
    """The minute job. `times` runs overlap, as two late ticks would."""
    await asyncio.gather(*(local_scheduler.tick() for _ in range(times)))
    return {"dials": len(DIALS)}


@app.post("/__verify__/settings")
async def set_settings(changes: dict = Body(...)) -> dict:
    for name in changes:
        if name not in TOGGLES:
            raise HTTPException(400, f"Only {', '.join(TOGGLES)} can be changed.")
    settings.__dict__.update(changes)
    return {"registration_open": settings.registration_open}


@app.post("/__verify__/retry-delay")
async def retry_delay(seconds: int = Body(..., embed=True)) -> dict:
    call_manager.RETRY_DELAY_SECONDS = seconds
    return {"seconds": seconds}


@app.post("/__verify__/outage")
async def outage(everything: bool = Body(False), only: list[str] = Body([])) -> dict:
    """No body ends the outage."""
    set_availability(not everything)
    db.down = set(only)
    return {"everything": everything, "only": only}


@app.post("/__verify__/lose")
async def lose(table: str = Body(...), op: str = Body(...)) -> dict:
    """The next such write is made, but the app is told it failed."""
    db.lose.append((table, op))
    return {"waiting": len(db.lose)}


@app.post("/__verify__/sarvam/translate")
async def sarvam_translate(request: Request) -> JSONResponse:
    """Stands where Sarvam's translate endpoint does: it refuses what the real one would, and
    answers with the target language's own name in front of the text."""
    body = await request.json()
    TRANSLATIONS.append(body)
    wrong = (
        request.headers.get("api-subscription-key") != "verify-sarvam-key"
        or MODES.get(body.get("model")) != body.get("mode")
        or body.get("source_language_code") not in LISTS["translate_source_language_code"]
        or body.get("target_language_code") not in LISTS["translate_target_language_code"]
        or not 0 < len(body.get("input", "")) <= 1000
    )
    if status := 400 if wrong else (TRANSLATE_STATUS[0] if TRANSLATE_STATUS[0] != 200 else None):
        return JSONResponse({"error": {"message": "refused"}}, status_code=status)
    native = languages.READING_LANGUAGES[body["target_language_code"]].native
    return JSONResponse({"translated_text": f"{native} · {body['input']}"})


@app.post("/__verify__/sarvam/transliterate")
async def sarvam_transliterate(request: Request) -> JSONResponse:
    """Stands where Sarvam's transliterate endpoint does, with a fixed line in Latin letters."""
    body = await request.json()
    TRANSLITERATIONS.append(body)
    wrong = (
        request.headers.get("api-subscription-key") != "verify-sarvam-key"
        or body.get("source_language_code") not in languages.CALL_LANGUAGES
        or body.get("target_language_code") != "en-IN"
        or not 0 < len(body.get("input", "")) <= 1000
    )
    if not wrong and FAILING["letters"] == "slow":
        await asyncio.sleep(8)
    elif status := 400 if wrong else (FAILING["letters"] if FAILING["letters"] != 200 else None):
        return JSONResponse({"error": {"message": "refused"}}, status_code=status)
    return JSONResponse({"transliterated_text": f"romanised {body['source_language_code']}"})


@app.websocket("/__verify__/sarvam/speech")
async def sarvam_speech(socket: WebSocket) -> None:
    """Stands where Bulbul does: half a second of tone for whatever it is asked to say."""
    wrong = (
        socket.headers.get("api-subscription-key") != "verify-sarvam-key"
        or socket.query_params.get("model") != settings.SARVAM_TTS_MODEL
    )
    if wrong:
        await socket.close()
        return
    await socket.accept()
    config = (await socket.receive_json())["data"]
    text = (await socket.receive_json())["data"]["text"]
    await socket.receive_json()  # the flush
    SPEECHES.append({"text": text, **config})
    if FAILING["speech"]:
        await socket.send_json({"type": "error", "data": {"code": 500}})
    else:
        tone = (b"\x00\x20" * 20 + b"\x00\xe0" * 20) * 200
        await socket.send_json({"type": "audio", "data": {"audio": base64.b64encode(tone).decode()}})
        await socket.send_json({"type": "event", "data": {"event_type": "final"}})
    await socket.close()


@app.post("/__verify__/failing")
async def failing(changes: dict = Body(...)) -> dict:
    FAILING.update(changes)
    return FAILING


@app.post("/__verify__/sarvam-status")
async def sarvam_status(status: int = Body(..., embed=True)) -> dict:
    TRANSLATE_STATUS[0] = status
    return {"status": status}


@app.post("/__verify__/sarvam/document/job/extract")
async def sarvam_document(request: Request) -> JSONResponse:
    """Stands where Sarvam Document AI does. A repeated Idempotency-Key gets the first job."""
    body, key = await request.body(), request.headers.get("idempotency-key")
    if request.headers.get("api-subscription-key") != "verify-sarvam-key" or not key:
        return JSONResponse({"error": {"message": "refused"}}, status_code=400)
    if DOCUMENT_ANSWER["status"] != 200:
        return JSONResponse({"error": {"message": "refused"}}, DOCUMENT_ANSWER["status"])
    if known := next((d for d in DOCUMENTS if d["key"] == key), None):
        return JSONResponse({"job_id": known["job_id"]})
    name = re.search(rb'filename="([^"]*)"', body)
    DOCUMENTS.append({"job_id": f"job-{len(DOCUMENTS) + 1}", "key": key, "bytes": len(body),
                      "file_name": name and name[1].decode(), "asked": 0})
    return JSONResponse({"job_id": DOCUMENTS[-1]["job_id"], "status": "queued"})


@app.get("/__verify__/sarvam/document/job/{job_id}/{what}")
async def sarvam_document_job(job_id: str, what: str) -> dict:
    """Still running the first time it is asked, as it nearly always is."""
    # Sarvam remembers a job through a restart of the app; a restarted stand-in is told it was asked.
    job = next((d for d in DOCUMENTS if d["job_id"] == job_id), {"asked": 1})
    if what == "results":
        rows = DOCUMENT_ANSWER["read"]
        return {**READ, "result": {**READ["result"], "medicines": rows}} if rows else READ
    job["asked"] += 1
    return {"status": "running" if job["asked"] == 1 else DOCUMENT_ANSWER["job"]}


@app.post("/__verify__/document-answer")
async def document_answer(changes: dict = Body(...)) -> dict:
    DOCUMENT_ANSWER.update(changes)
    return DOCUMENT_ANSWER


def _off_the_spec(body: dict, size: int, key: str | None) -> list[str]:
    """What of a request Sarvam's published API would refuse."""
    wrong = [] if key == "verify-sarvam-key" else ["key"]
    wrong += [name for name in body if name not in SECOND_SPEC["request_fields"]]
    model = SECOND_SPEC["models"].get(body.get("model"))
    if model is None:
        wrong.append("model")
    elif body.get("reasoning_effort") not in model["reasoning_effort"]:
        wrong.append("reasoning_effort")
    for message in body.get("messages", []):
        for part in message.get("content", []):
            if part.get("type") not in SECOND_SPEC["content_part_types"]:
                wrong.append("part type")
            if part.get("type") == "image_url":
                image = part["image_url"]
                if not image["url"].startswith(tuple(SECOND_SPEC["image_url_prefixes"])):
                    wrong.append("picture")
                if image.get("detail") not in SECOND_SPEC["image_detail"]:
                    wrong.append("detail")
    shape = body.get("response_format", {})
    named = shape.get("json_schema", {}).get("name", "")
    if shape.get("type") != SECOND_SPEC["response_format_type"] or not re.fullmatch(
        SECOND_SPEC["json_schema_name_pattern"], named
    ):
        wrong.append("response_format")
    if size > SECOND_SPEC["max_request_bytes"]:
        wrong.append("size")
    return wrong


@app.post("/__verify__/sarvam/second-reader")
async def sarvam_second_reader(request: Request) -> JSONResponse:
    """Stands where Sarvam's chat API does when it is asked to read a photo."""
    raw = await request.body()
    body = json.loads(raw)
    wrong = _off_the_spec(body, len(raw), request.headers.get(SECOND_SPEC["key_header"]))
    # Kept without the picture: a leg looks in what is left for anything it was not to be told.
    picture = ""
    for message in body.get("messages", []):
        for part in message.get("content", []):
            if part.get("type") == "image_url":
                picture, part["image_url"]["url"] = part["image_url"]["url"], "<picture>"
    SECOND_READS.append({"request": body, "picture": picture, "wrong": wrong})
    if wrong:
        return JSONResponse({"error": {"message": "refused"}}, status_code=400)
    await asyncio.sleep(SECOND_ANSWER["delay"])
    if SECOND_ANSWER["status"] != 200:
        return JSONResponse({"error": {"message": "refused"}}, SECOND_ANSWER["status"])
    rows = SECOND_ANSWER["rows"]
    content = json.dumps({"medicines": READ["result"]["medicines"] if rows is None else rows})
    answer = json.loads(json.dumps(SECOND_SPEC["response"]))
    answer["model"] = body["model"]
    answer["choices"][0]["finish_reason"] = SECOND_ANSWER["finish"]
    answer["choices"][0]["message"]["content"] = content
    return JSONResponse(answer)


@app.post("/__verify__/second-answer")
async def second_answer(changes: dict = Body(...)) -> dict:
    SECOND_ANSWER.update(changes)
    return SECOND_ANSWER


@app.post("/__verify__/sarvam/llm/chat/completions")
async def sarvam_llm(body: dict = Body(...)) -> dict:
    """Stands where Sarvam 105B does after a call: the note a leg asked for, or a memory."""
    if body["response_format"]["json_schema"]["name"] == summarize.ExtractedReport.__name__:
        written = summarize.ExtractedReport(
            medicines=NOTE["medicines"],
            summary="Asha has said what she feels today.",
            concerns=NOTE["concerns"],
        ).model_dump_json()
    else:
        written = json.dumps({"context": "Asha had a call."})
    return {"choices": [{"message": {"content": written}}]}


@app.post("/__verify__/note")
async def note(changes: dict = Body(...)) -> dict:
    NOTE.update(changes)
    return NOTE


@app.post("/__verify__/next-call/{parent_id}")
async def next_call(parent_id: str) -> dict:
    """What the next call to them would know, be told and ask, loaded as the voice agent loads it."""
    context = await voice_agent._load_parent_context(parent_id)
    asks = [{"name": item.dose.name, "dose": item.dose.meal, "question": item.lines[0]}
            for item in bounded.agenda(context, bounded.local_now(context)) if item.dose]
    return {"context": context, "prompt": prompts.build_system_prompt(context), "asks": asks}


@app.post("/__verify__/sarvam/decisions")
async def sarvam_decisions(request: Request) -> JSONResponse:
    """Stands where Sarvam's Decisions API does: it refuses what the documentation says the real
    one would, and picks for each worry, and for the family, the option a leg has set."""
    body = await request.json()
    DECISIONS.append(body)
    wrong = refusal_of(body, request.headers)
    if status := 422 if wrong else (DECIDING["status"] if DECIDING["status"] != 200 else None):
        return JSONResponse({"error": {"message": wrong or "refused"}}, status_code=status)
    if DECIDING["raw"] is not None:
        return Response(DECIDING["raw"], media_type="application/json")
    answers = {}
    for key, question in body["questions"].items():
        # The question for the family names no worry: a leg sets it under "family". Which line put
        # a question of the family's is asked apart from which answers it: a leg sets it under "put".
        if key == "family":
            picked = DECIDING["answers"].get("family", ["none", 0.99])
        else:
            named = DECIDING["put" if key.startswith("put_") else "answers"]
            picked = next(
                (pick for worry, pick in named.items() if f'"{worry}"' in question["instructions"]),
                ["none", 0.99],
            )
        answers[key] = chosen(question, *picked)
    return JSONResponse({"model": body["model"], "answers": answers})


@app.post("/__verify__/decisions")
async def decisions_answer(changes: dict = Body(...)) -> dict:
    DECIDING.update(changes)
    return DECIDING


@app.post("/__verify__/sarvam/dictate")
async def sarvam_dictate(request: Request) -> JSONResponse:
    """Stands where Sarvam's Dictate does: it refuses what the published API would, and answers
    with what a leg has set, in the shape of the published response."""
    head = f"Content-Type: {request.headers.get('content-type')}\r\n\r\n".encode()
    form, sound = {}, {}
    for part in message_from_bytes(head + await request.body(), policy=HTTP).iter_parts():
        name = part.get_param("name", header="content-disposition")
        if name == "file":
            data = part.get_payload(decode=True)
            sound = {"type": part.get_content_type(), "name": part.get_filename(), "bytes": len(data)}
        else:
            form[name] = part.get_payload(decode=True).decode()
    DICTATIONS.append({**form, "file": sound})
    wrong = (
        request.headers.get("api-subscription-key") != "verify-sarvam-key"
        or not set(form) | {"file"} <= set(DICTATE_SPEC["request_fields"])
        or form.get("language_code") not in DICTATE_SPEC["language_code"]
        or form.get("mode") not in DICTATE_SPEC["mode"]
        or len(form.get("output_rules", "")) > DICTATE_SPEC["max_output_rules_characters"]
        or not 0 < sound.get("bytes", 0) <= DICTATE_SPEC["max_file_bytes"]
    )
    if status := 422 if wrong else (DICTATING["status"] if DICTATING["status"] != 200 else None):
        return JSONResponse({"error": {"message": "refused"}}, status_code=status)
    listed = json.dumps({"questions": DICTATING["questions"]}, ensure_ascii=False)
    return JSONResponse(DICTATE_SPEC["response"] | {
        "transcript": DICTATING["transcript"], "text": DICTATING["text"],
        "language_code": form["language_code"],
        "output": {"text": listed, "degraded": None, "usage": {}},
    })


@app.post("/__verify__/dictate")
async def dictate_answer(changes: dict = Body(...)) -> dict:
    DICTATING.update(changes)
    return DICTATING


def _dubbing(request: Request, what: str, **kept) -> None:
    """Every request of Content Studio's, with whether it carried the key."""
    DUBBING.append({"what": what, "method": request.method, "key": DUB_SPEC["key_header"] in request.headers, **kept})


def _keyed(request: Request) -> None:
    if request.headers.get(DUB_SPEC["key_header"]) != "verify-sarvam-key":
        raise HTTPException(401, "No key.")


@app.post("/__verify__/sarvam/dubbing/jobs")
async def dubbing_create(request: Request) -> JSONResponse:
    """Stands where Content Studio does: it refuses what the documentation says the real one would."""
    body = await request.json()
    _dubbing(request, "create", body=body)
    _keyed(request)
    if not set(body) <= set(DUB_SPEC["create_fields"]) or not set(body["target_langs"]) <= set(DUB_SPEC["target_langs"]):
        return JSONResponse({"error": {"message": "refused"}}, status_code=400)
    job = f"dub_{len(DUB_JOBS) + 1}"
    DUB_JOBS[job] = {"body": body, "sound": b"", "looked": {}, "started": False}
    cloning = body.get("voice_cloning", True) if DUB_ANSWER["cloning"] is None else DUB_ANSWER["cloning"]
    upload = f"http://127.0.0.1:{args.port}/__verify__/dubbing-store/{job}?sig=x"
    answer = json.loads(json.dumps(DUB_SPEC["create_response"]))
    answer["data"] |= {"job_id": job, "upload_url": upload, "voice_cloning": cloning}
    return JSONResponse(answer)


@app.put("/__verify__/dubbing-store/{job}")
async def dubbing_upload(job: str, request: Request) -> Response:
    sound = await request.body()
    _dubbing(request, "upload", job=job, bytes=len(sound))
    if request.headers.get("x-ms-blob-type") != DUB_SPEC["upload_headers"]["x-ms-blob-type"]:
        return Response(status_code=400)
    DUB_JOBS[job]["sound"] = sound
    return Response(status_code=201)


@app.post("/__verify__/sarvam/dubbing/jobs/{job}/start")
async def dubbing_start(job: str, request: Request) -> dict:
    _dubbing(request, "start", job=job)
    _keyed(request)
    if job == DUB_ANSWER["refuse_start"]:
        raise HTTPException(400, "This job cannot be started.")
    DUB_JOBS[job]["started"] = True
    return {"status": "success"}


@app.get("/__verify__/sarvam/dubbing/jobs/{job}/live-status")
async def dubbing_status(job: str, request: Request) -> dict:
    """Still running the first time it is asked."""
    _dubbing(request, "status", job=job)
    _keyed(request)
    _stumble("status", 502)
    looked = DUB_JOBS[job]["looked"]
    looked["status"] = looked.get("status", 0) + 1
    state = "in_progress" if looked["status"] == 1 else "completed"
    if not DUB_JOBS[job]["started"]:
        state = "not_started"
    return {"status": "success", "data": {"job_id": job, "status": state}}


@app.get("/__verify__/sarvam/dubbing/jobs/{job}/export-status")
async def dubbing_exports(job: str, request: Request, limit: int = DUB_SPEC["export_status_default_limit"]) -> dict:
    """Five entries unless more are asked for, as the API does."""
    _dubbing(request, "exports", job=job, limit=limit)
    _keyed(request)
    _stumble("exports", 502)
    store = f"http://127.0.0.1:{args.port}/__verify__/dubbing-store/{job}"
    entries = [
        {"id": f"{language}-{kind}", "target_language": language, "export_type": kind, "status": "completed",
         "download_url": f"{store}/{language}/{kind}?sig=x"}
        for language in DUB_JOBS[job]["body"]["target_langs"] for kind in DUB_JOBS[job]["body"]["export_options"]
    ]
    return {"status": "success", "data": {"exports": entries[:limit]}}


def _stumble(kind: str, status: int) -> None:
    if DUB_ANSWER["stumble"].get(kind, 0) > 0:
        DUB_ANSWER["stumble"][kind] -= 1
        raise HTTPException(status, "A bad moment.")


def _stretches(sound: bytes) -> tuple[int, array.array, list[list[int]]]:
    """A file's rate, its samples, and where there is sound, in samples."""
    with wave.open(io.BytesIO(sound), "rb") as opened:
        rate, samples = opened.getframerate(), array.array("h", opened.readframes(opened.getnframes()))
    step, stretches = rate // 10, []
    for at in range(0, len(samples), step):
        if any(samples[at : at + step]):
            if stretches and at - stretches[-1][1] < step * 5:
                stretches[-1][1] = at + step
            else:
                stretches.append([at, at + step])
    return rate, samples, stretches


@app.get("/__verify__/dubbing-store/{job}/{language}/{kind}")
async def dubbing_download(job: str, language: str, kind: str, request: Request) -> Response:
    """The "dub" is the sound that was sent, so a leg can see where each turn was put. Its subtitles
    are a line for each stretch of sound."""
    _dubbing(request, "download", job=job, language=language, kind=kind)
    _stumble("download", 500)
    sound = DUB_JOBS[job]["sound"]
    rate, samples, stretches = _stretches(sound)
    if kind == "audio":
        if DUB_ANSWER["longer"] and job == "dub_1":
            start = stretches[0][1]
            for at in range(start, start + round(DUB_ANSWER["longer"] * rate)):
                samples[at] = 6000 if at % 2 else -6000
            out = io.BytesIO()
            with wave.open(out, "wb") as written:
                written.setnchannels(1)
                written.setsampwidth(2)
                written.setframerate(rate)
                written.writeframes(samples.tobytes())
            sound = out.getvalue()
        return Response(sound, media_type="audio/wav")
    stamp = lambda n: f"00:{n // rate // 60:02d}:{n // rate % 60:02d},{n % rate * 1000 // rate:03d}"
    cues = "".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{language} line {i}\n\n" for i, (a, b) in enumerate(stretches, 1))
    return Response(cues.encode("utf-8-sig"), media_type="text/plain")


@app.post("/__verify__/dub-answer")
async def dub_answer(changes: dict = Body(...)) -> dict:
    DUB_ANSWER.update(changes)
    return DUB_ANSWER


@app.api_route("/__verify__/agents/{service}/{path:path}", methods=["GET", "POST"])
async def voice_agents_api(service: str, path: str, request: Request) -> JSONResponse:
    status, answer = AGENTS.respond(request.method, str(request.url), request.headers.get("x-api-key"),
                                    await request.body())
    return JSONResponse(answer, status_code=status)


@app.post("/__verify__/agents")
async def agents_behaviour(changes: dict = Body(...)) -> dict:
    """How the stand-in behaves: how many looks a run takes, a start whose answer is lost."""
    AGENTS.__dict__.update(changes)
    return changes


@app.post("/__verify__/talking")
async def talking(changes: dict = Body(...)) -> dict:
    TALKING.update(changes)
    return TALKING


def _from_server(kind: str, **fields) -> dict:
    return {"type": kind, "origin": "server", "timestamp": time.time(), **fields}


# A fifth of a second of tone, as Asha's voice.
_VOICE = base64.b64encode((b"\x00\x20" * 20 + b"\x00\xe0" * 20) * 80).decode()


@app.websocket("/__verify__/agent-socket")
async def agent_socket(socket: WebSocket) -> None:
    """Stands where a Voice Agents talk does, speaking the SDK's own protocol. It greets, hears the
    microphone, says the parent forgot a tablet and has Asha tell her to take it now."""
    await socket.accept()
    started = await socket.receive_json()
    talk = {"query": dict(socket.query_params), "start": started, "audio_chunks": 0, "pong": False, "closed": False}
    TALKS.append(talk)
    if started.get("type") != "client.action.interaction_start":
        await socket.close()
        return
    greeting = (started.get("agent_variables") or {}).get("greeting", rehearsal_stand_in.GREETING)

    async def say(role: str, text: str) -> None:
        await socket.send_json(_from_server("server.event.transcription", role=role, content=text))
        if role == "bot":
            await socket.send_json(_from_server("server.media.audio_chunk", audio_base64=_VOICE, status="pending"))
            await socket.send_json(_from_server("server.media.audio_chunk", audio_base64="", status="completed"))

    try:
        await socket.send_json(_from_server("server.action.interaction_connected", interaction_id="talk-1",
                                            reference_id="ref-1"))
        await socket.send_json(_from_server("server.system.ping", event_id=1))
        # A kind of message the SDK does not know: it writes such a one, whole, into the console.
        await socket.send_json(_from_server("server.event.not_yet_known", content=rehearsal_stand_in.FORGOT))
        await say("bot", greeting)
        heard = False
        while True:
            message = await socket.receive_json()
            if message["type"] == "client.system.pong":
                talk["pong"] = True
            elif message["type"] == "client.media.audio_chunk":
                talk["audio_chunks"] += 1
                if talk["audio_chunks"] >= 5 and not heard:
                    heard = True
                    await say("user", rehearsal_stand_in.FORGOT)
                    await say("bot", rehearsal_stand_in.SLIP)
                    if TALKING["then"] == "hangup":
                        await socket.send_json(_from_server("server.action.interaction_end"))
    except (WebSocketDisconnect, RuntimeError):
        talk["closed"] = True


@app.post("/__verify__/start-call/{parent_id}/{call_id}")
async def start_call(parent_id: str, call_id: str) -> dict:
    """The two steps a call begins with in the voice agent: what it knows of them, and which call
    has each question of the family's."""
    context = await voice_agent._load_parent_context(parent_id)
    await questions.mark_asked(context.get("questions") or [], call_id)
    return {"context": context, "prompt": prompts.build_system_prompt(context)}


@app.post("/__verify__/older-database")
async def older_database() -> dict:
    """Give the database the shape the release before languages left it. Restart straight after."""
    for sql in ADDED_SINCE_M2_3:
        real.run(Statement(sql, (), "", "rpc"))
    return {"removed": list(ADDED_SINCE_M2_3)}


@app.post("/__verify__/finalize")
async def finalize(
    call_id: str = Body(...), parent: dict = Body(...), transcript: str = Body(...)
) -> dict:
    """End a call as the voice agent does once the line is closed, without waiting for it."""
    verified = []
    if parent.get("reminders"):  # only a loaded context has doses to have asked about
        # Each line of hers was heard out before the parent began to answer it.
        timeline = [(bounded.PLAYED if role == "Assistant" else bounded.PARENT, words)
                    for role, _, words in (line.partition(": ") for line in transcript.split("\n"))]
        verified = bounded.verified(timeline, bounded.agenda(parent, bounded.local_now(parent)),
                                    spoken.for_parent(parent))
    task = asyncio.create_task(
        post_call.finalize_call(
            call_id, parent, transcript,
            accepted_metrics={}, dynamic_reschedule=None, voicemail=False, verified=verified,
        )
    )
    FINISHING.add(task)
    task.add_done_callback(FINISHING.discard)
    return {"started": True}


@app.post("/__verify__/restart")
async def restart() -> dict:
    """Replace this process with a fresh one: everything in memory is lost, the database stays."""
    os.environ["VERIFY_RESTARTED"] = "1"
    command = [sys.executable, *sys.argv]
    asyncio.get_running_loop().call_later(0.3, os.execv, sys.executable, command)
    return {"restarting": True}


@app.post("/__verify__/restore")
async def restore() -> dict:
    set_availability(True)
    db.down.clear()
    before = {"tables": counts(), "dials": len(DIALS), "timers": len(local_scheduler._timers)}
    await local_scheduler.shutdown()
    reset()
    after = {"tables": counts(), "dials": len(DIALS), "timers": len(local_scheduler._timers)}
    return {"before": before, "after": after}


if __name__ == "__main__":
    if not RESTARTED:
        reset()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
