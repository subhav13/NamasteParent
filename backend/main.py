"""FastAPI entry point."""

import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import database
from app.logger import logger
from app.routers import (
    auth,
    calls,
    cron,
    family_calls,
    parents,
    prescriptions,
    questions,
    speech,
    translate,
    user,
)
from app.services import local_scheduler
from app.startup import validate_startup
from config import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_startup()
    await asyncio.to_thread(database.prepare)
    await database.check_connection()

    tasks: list[asyncio.Task] = []
    if settings.VOICE_AGENT_ENABLED:
        from app.voice.agent import start_agent

        tasks.append(asyncio.create_task(start_agent()))
        if settings.SCHEDULER_BACKEND == "local":
            tasks.append(asyncio.create_task(local_scheduler.run_forever()))
    else:
        logger.warning("[Server] VOICE_AGENT_ENABLED is false; no calls will be placed.")

    yield

    for task in tasks:
        task.cancel()
    for task in tasks:
        with suppress(asyncio.CancelledError):
            await task
    await local_scheduler.shutdown()


async def health() -> dict:
    from app.voice.agent import is_agent_connected

    return {
        "status": "ok",
        "voice_provider": settings.VOICE_PROVIDER,
        "voice_agent_connected": is_agent_connected(),
        "scheduler_backend": settings.SCHEDULER_BACKEND,
    }


def create_application() -> FastAPI:
    if settings.OWNER_CALL_ONLY:
        from app.routers.owner_call import create_app

        return create_app()

    docs = not settings.is_production
    app = FastAPI(
        title="NamasteParent API",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["*"],
    )
    for module in (auth, parents, family_calls, questions, prescriptions, user, calls, cron, translate, speech):
        app.include_router(module.router, prefix="/api")
    app.get("/health")(health)
    return app


app = create_application()
