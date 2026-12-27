"""Talk to Asha yourself: you play the parent, in the browser, for under two minutes.

The browser's SDK asks its base address for a single-use link to the agent. That request is
answered here, with the server's key and the server's own IDs: whatever IDs the browser puts in the
path are ignored, so it can reach no other agent, and the key never reaches it.
"""

import math
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import database
from app.dependencies import get_current_user_id
from app.logger import logger
from app.services import rehearsal, voice_agents
from app.services.communications_guard import CommunicationsStoppedError, ensure_communications_allowed
from config import settings

router = APIRouter(prefix="/rehearsal", tags=["rehearsal"])

RUPEES_A_MINUTE = 3.5  # Sarvam's price, each started minute
NOT_ON = "Talking to Asha is not switched on here."
USED_UP = "Today's talks are used up. They start again at midnight UTC."
STOPPED = "Calls are stopped on this server."
# Why Sarvam gave no link is for the log: no credits or a refused key is nobody's business but ours.
NOT_AVAILABLE = "Talking to Asha is not available right now. Nothing was started."

Authorization = Annotated[str | None, Header()]


class Line(BaseModel):
    who: Literal["asha", "parent"]
    text: str = Field(max_length=1000)


class Lines(BaseModel):
    language: Literal[*rehearsal.LANGUAGES.values()]  # the talk's, by name, as `offer` gave it
    lines: list[Line] = Field(max_length=120)


def _on() -> bool:
    return settings.REHEARSAL_ENABLED and voice_agents.can_test()


def _limit(who: str) -> int:
    return settings.REHEARSAL_OPEN_PER_DAY if who == "open" else settings.REHEARSAL_PER_DAY


async def _stopped() -> bool:
    try:
        await ensure_communications_allowed()
    except CommunicationsStoppedError:
        return True
    return False


async def _closed(who: str) -> str | None:
    """Why there is no talk to be had now, if there is none. Counts nothing: `link` still does."""
    if await _stopped():
        return STOPPED
    return USED_UP if await database.rehearsals_today(who) >= _limit(who) else None


async def _who(authorization: Authorization = None) -> Literal["signed", "open"]:
    """Signed in, or a visitor where visitors are allowed. A bad token is refused, never demoted."""
    if authorization is None and settings.REHEARSAL_OPEN_PER_DAY > 0:
        return "open"
    await get_current_user_id(authorization)
    return "signed"


# A dependency, so that a stranger is refused before anything they sent is read.
Who = Annotated[Literal["signed", "open"], Depends(_who)]


@router.get("")
async def offer(who: Who) -> dict:
    """Whether there is anything to offer, what it costs, what a talk in each language is told, and
    why there is none now, so that nobody gives the microphone to be refused."""
    if not _on():
        return {"available": False}
    return {
        "available": True,
        "closed": await _closed(who),
        "seconds": settings.REHEARSAL_SECONDS,
        "rupees": math.ceil(settings.REHEARSAL_SECONDS / 60) * RUPEES_A_MINUTE,
        "languages": [
            {"name": name, "variables": rehearsal.variables(code)} for code, name in rehearsal.LANGUAGES.items()
        ],
    }


@router.get("/orgs/{org}/workspaces/{workspace}/apps/{app}/url")
async def link(org: str, workspace: str, app: str, who: Who) -> JSONResponse:
    if not _on():
        raise HTTPException(status_code=404, detail=NOT_ON)
    if await _stopped():
        raise HTTPException(status_code=503, detail=STOPPED)
    if not await database.take_rehearsal(who, _limit(who)):
        raise HTTPException(status_code=429, detail=USED_UP)
    try:
        async with httpx.AsyncClient(timeout=voice_agents.TIMEOUT_SECONDS) as client:
            session = await voice_agents.session(client)
    except voice_agents.VoiceAgentsFailed as e:
        await database.return_rehearsal(who)
        logger.warning(f"[Rehearsal] {e}")
        raise HTTPException(status_code=503, detail=NOT_AVAILABLE) from e
    return JSONResponse(session.model_dump(), headers={"Cache-Control": "private, no-store"})


@router.post("/check")
async def check(payload: Lines, who: Who) -> dict:
    """What our own sentence check makes of what was said. Nothing is kept or logged."""
    if not _on():
        raise HTTPException(status_code=404, detail=NOT_ON)
    said = [(line.who == "asha", line.text) for line in payload.lines]
    language = next(code for code, name in rehearsal.LANGUAGES.items() if name == payload.language)
    return {"lines": [{"now": now} for now in rehearsal.review(said, language)]}
