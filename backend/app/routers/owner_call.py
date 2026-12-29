"""Same-origin owner console. The family routers, cron and callbacks are never mounted."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool

from app import database
from app.db.query import Statement
from app.logger import logger
from app.schemas import Credentials
from app.security import tokens
from app.services import auth_service, owner_call, owner_enrollment, piopiy_calls
from app.voice.owner_session import connected
from config import settings

AUDIENCE = "namasteparent-owner-test"


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str
    consent: StrictBool


async def authenticate(authorization: Annotated[str | None, Header()] = None) -> int:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401)
    try:
        claims = jwt.decode(
            authorization[7:], settings.JWT_SECRET, algorithms=[tokens.ALGORITHM],
            issuer=tokens.ISSUER, audience=AUDIENCE,
            options={"require": ["sub", "ver", "exp", "iat"]},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(403) from None
    if claims["sub"] != settings.OWNER_ACCOUNT_ID or claims.get("release") != settings.RENDER_GIT_COMMIT:
        raise HTTPException(403)
    account = await database.get_session(claims["sub"])
    if not account or account["deleted_at"] or account["token_version"] != claims["ver"]:
        raise HTTPException(403)
    return claims["ver"]


Version = Annotated[int, Depends(authenticate)]


async def run_once(attempt: owner_call.Attempt) -> None:
    try:
        await piopiy_calls.run_owner_call(attempt)
    except Exception:
        # Provider errors may contain credentials or phone numbers. Never retry.
        logger.error("Owner test failed or outcome unknown. The grant remains spent.")


def create_app() -> FastAPI:
    tasks = set()

    @asynccontextmanager
    async def lifespan(app):
        owner_call.validate()
        # No schema initialization, recovery, family queries or provider connection at startup.
        await asyncio.to_thread(database.backend().run, Statement(
            "SELECT release_sha FROM owner_call WHERE id=1", (), "owner_call", "select"
        ))
        if owner_enrollment.configured():
            await asyncio.to_thread(database.backend().run, Statement(
                "SELECT id FROM owner_enrollment WHERE id=1", (), "owner_enrollment", "select"
            ))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def protect(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; "
            "connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Invalid request."}, status_code=422)

    @app.exception_handler(database.DatabaseError)
    async def unavailable(request, exc):
        return JSONResponse({"detail": "Test unavailable."}, status_code=503)

    @app.get("/health")
    async def health():
        return {"status": "ok", "voice_provider": settings.VOICE_PROVIDER, "voice_agent_connected": connected(),
                "scheduler_backend": "disabled"}

    @app.get("/owner-call")
    async def page():
        return FileResponse(Path(__file__).with_name("owner_call.html"))

    @app.get("/owner-call.js")
    async def script():
        return FileResponse(Path(__file__).with_name("owner_call.js"), media_type="text/javascript")

    @app.post("/owner-call/login")
    async def login(credentials: Credentials):
        owner = settings.OWNER_ACCOUNT_ID
        if not auth_service.limiter.attempt(owner):
            raise HTTPException(429)
        version = await owner_enrollment.login_version(credentials)
        if version is None:
            raise HTTPException(401)
        auth_service.limiter.clear(owner)
        now = datetime.now(UTC)
        token = jwt.encode(
            {"sub": owner, "ver": version, "release": settings.RENDER_GIT_COMMIT, "iss": tokens.ISSUER,
             "aud": AUDIENCE, "iat": now, "exp": now + timedelta(minutes=15)},
            settings.JWT_SECRET, algorithm=tokens.ALGORITHM,
        )
        return {"access_token": token}

    @app.post("/owner-call/prepare")
    async def prepare(body: Confirmation, version: Version):
        if not body.consent:
            raise HTTPException(403)
        try:
            await asyncio.to_thread(owner_call.prepare, settings.OWNER_ACCOUNT_ID, version, body.number)
        except owner_call.Refused:
            raise HTTPException(403) from None
        return {"status": "prepared"}

    @app.post("/owner-call/start", status_code=202)
    async def start(body: Confirmation, version: Version):
        if not body.consent:
            raise HTTPException(403)
        try:
            attempt = await asyncio.to_thread(
                owner_call.consume, settings.OWNER_ACCOUNT_ID, version, body.number
            )
        except owner_call.Refused:
            raise HTTPException(403) from None
        task = asyncio.create_task(run_once(attempt))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return {"status": "attempt_consumed"}

    @app.post("/owner-call/stop")
    async def stop(version: Version):
        await asyncio.to_thread(owner_call.stop, settings.OWNER_ACCOUNT_ID)
        return {"status": "stop_requested"}

    return app
