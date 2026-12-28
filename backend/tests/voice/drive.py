"""The guard alone: a transcript, the model's words, and what would be sent to the voice."""

from piopiy.frames.frames import (
    AggregatedTextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
)
from piopiy.processors.frame_processor import FrameDirection

from app.voice.session import CallSession
from app.voice.spoken_guard import SpokenGuard

PARENT = {"id": "parent-1", "name": "Sunita", "child_name": "Ravi", "timezone": "Asia/Kolkata"}


def session_for(language: str, transcript: list[str] = (), medicines: tuple = (), **parent) -> CallSession:
    """A call under way. The medicines are confirmed ones with no time set, so none falls due."""
    reminders = [
        {"kind": "medicine", "title": m, "slots": [], "starts_on": "2026-01-01", "ends_on": None}
        for m in medicines
    ]
    session = CallSession("call-1", "log-1", {**PARENT, "language": language, "reminders": reminders, **parent})
    session.transcript = list(transcript)

    async def nothing(*args, **kwargs):
        return None

    session.hang_up = session.stop = nothing
    return session


class Driven:
    """One guard on one call. `reply` is one turn of the model's, in any number of pieces."""

    def __init__(self, session: CallSession):
        self.session, self.said = session, []
        self.guard = SpokenGuard(session)

        async def push(frame, direction=FrameDirection.DOWNSTREAM):
            if isinstance(frame, AggregatedTextFrame):
                self.said.append(frame.text)

        self.guard.push_frame = push
        self.guard.create_task = lambda coroutine, *a, **k: coroutine.close()

    async def send(self, frame):
        await self.guard.process_frame(frame, FrameDirection.DOWNSTREAM)

    async def reply(self, *pieces: str, tools: dict | None = None) -> list[str]:
        start = len(self.said)
        await self.send(LLMFullResponseStartFrame())
        for piece in pieces:
            await self.send(LLMTextFrame(piece))
        self.session.tools_called |= tools or {}
        await self.send(LLMFullResponseEndFrame())
        return self.said[start:]


async def heard_from(language: str, transcript: list[str], medicines: tuple, reply: str) -> tuple[list[str], CallSession]:
    session = session_for(language, transcript, medicines)
    return await Driven(session).reply(reply), session
