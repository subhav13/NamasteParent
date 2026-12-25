#!/usr/bin/env python3
"""The real backend with stand-ins at its outside edges, for verification only.

Real: routes, auth dependency, scheduler tick and timers, webhook check, call rules.
Stand-ins: database (in memory), Supabase sign-in, Piopiy dialler, voice agent connection.
"""

import argparse
import asyncio
import base64
import json
import sys
import time
import types
from types import SimpleNamespace

from isolation import isolate

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, required=True)
parser.add_argument("--web-port", type=int, required=True)
args = parser.parse_args()

isolate(
    {
        "APP_ENV": "development",
        "VOICE_PROVIDER": "sarvam",
        "SARVAM_API_KEY": "verify-sarvam-key",
        "VOICE_AGENT_ENABLED": "false",
        "SCHEDULER_BACKEND": "local",
        "CORS_ORIGINS": f"http://127.0.0.1:{args.web_port}",
        "PIOPIY_API_TOKEN": "verify-piopiy-token",
        "AGENT_ID": "verify-agent",
        "AGENT_TOKEN": "verify-agent-token",
        "PIOPIY_CALLER_ID": "910000000000",
        "PIOPIY_WEBHOOK_SECRET": "verify-webhook-secret",
    }
)

agent = types.ModuleType("app.voice.agent")
agent.is_agent_connected = lambda: True
agent.validate_voice_config = lambda: None
sys.modules["app.voice.agent"] = agent

import piopiy.voice.client  # noqa: E402
import uvicorn  # noqa: E402
from fake_supabase import FakeSupabase  # noqa: E402
from fastapi import Body, HTTPException, Request  # noqa: E402

from app import database, dependencies  # noqa: E402
from app.services import call_manager, communications_guard, local_scheduler  # noqa: E402
from main import app  # noqa: E402

USER = {"id": "00000000-0000-4000-8000-000000000001", "email": "verify@example.com"}
DIALS: list[dict] = []
TOKENS: set[str] = set()
db = FakeSupabase()


def reset() -> None:
    db.tables.clear()
    db.failures.clear()
    db.lost.clear()
    DIALS.clear()
    db.add("system_controls", {"id": "communications", "communications_stopped": False})
    db.add("users", {**USER, "name": "Verify"})


class Dialler:
    def __init__(self, token):
        self.ai = SimpleNamespace(call=self.call)
        self.voice = SimpleNamespace(hangup=lambda **_: None)

    def call(self, **options):
        DIALS.append(options)
        return {"status": "queued"}


class Rejected(Exception):
    status = 401


def fetch_auth_user(token):
    if token not in TOKENS:
        raise Rejected()
    return SimpleNamespace(user=SimpleNamespace(id=USER["id"]))


reset()
database._supabase = db
communications_guard._fresh_service_client = lambda: db
dependencies._fetch_auth_user = fetch_auth_user
piopiy.voice.client.RestClient = Dialler
call_manager.RETRY_DELAY_SECONDS = 1  # really 12 minutes


# --- the parts of Supabase Auth the dashboard uses ---------------------------


def session() -> dict:
    expires = int(time.time()) + 3600
    claims = {"sub": USER["id"], "exp": expires, "role": "authenticated", "n": len(TOKENS)}
    part = lambda data: base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    token = f"{part({'alg': 'HS256', 'typ': 'JWT'})}.{part(claims)}.verify"
    TOKENS.add(token)
    user = {**USER, "aud": "authenticated", "role": "authenticated", "app_metadata": {},
            "user_metadata": {}, "created_at": "2030-01-01T00:00:00Z"}
    return {"access_token": token, "token_type": "bearer", "expires_in": 3600,
            "expires_at": expires, "refresh_token": "verify-refresh", "user": user}


@app.post("/auth/v1/token")
async def token() -> dict:
    return session()


@app.get("/auth/v1/user")
async def auth_user(request: Request) -> dict:
    if request.headers.get("authorization", "").removeprefix("Bearer ") not in TOKENS:
        raise HTTPException(401)
    return session()["user"]


@app.post("/auth/v1/logout", status_code=204)
async def logout() -> None:
    return None


# --- harness controls: set up preconditions and read state. Never in the product. ---


@app.get("/__verify__/state")
async def state() -> dict:
    return {
        "isolated": database._supabase is db,
        "tables": db.tables,
        "dials": DIALS,
        "timers": sorted(local_scheduler._timers),
    }


@app.post("/__verify__/seed/{table}")
async def seed(table: str, row: dict = Body(...)) -> dict:
    return db.add(table, row)


@app.patch("/__verify__/row/{table}/{row_id}")
async def patch(table: str, row_id: str, changes: dict = Body(...)) -> dict:
    row = db.row(table, row_id)
    row.update(changes)
    return row


@app.post("/__verify__/tick")
async def tick(times: int = Body(1, embed=True)) -> dict:
    """The minute job. `times` runs overlap, as two late ticks would."""
    await asyncio.gather(*(local_scheduler.tick() for _ in range(times)))
    return {"dials": len(DIALS)}


def counts() -> dict:
    return {name: len(rows) for name, rows in sorted(db.tables.items())}


@app.post("/__verify__/restore")
async def restore() -> dict:
    before = {"tables": counts(), "dials": len(DIALS), "timers": len(local_scheduler._timers)}
    await local_scheduler.shutdown()
    reset()
    after = {"tables": counts(), "dials": len(DIALS), "timers": len(local_scheduler._timers)}
    return {"before": before, "after": after}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
