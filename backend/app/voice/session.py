"""State of one live call, shared by the tools and both speech providers."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from piopiy.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    DataFrame,
    Frame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSTextFrame,
    VADUserStartedSpeakingFrame,
)
from piopiy.processors.frame_processor import FrameDirection, FrameProcessor

from app.voice.bounded import BEGAN, NOTHING, PARENT, PLAYED, Talk
from app.voice.heuristics import is_carrier_recording

# A recording announces itself in its first few utterances.
VOICEMAIL_CHECK_UTTERANCES = 3


async def _noop() -> None:
    return None


class HouseLine(LLMTextFrame):
    """A line of ours that travels as the model's words do: a goodbye, a retry."""


@dataclass
class PlayedOut(DataFrame):
    """Follows a reply's sound down the line, so it arrives only once all of it has been sent. An
    interruption drops it with the sound."""

    text: str = ""


@dataclass
class HeardNothing(DataFrame):
    """A sound the parent made that had no words in it."""


class SpeechState:
    """Tracks whether the assistant's audio is currently playing."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.stopped = asyncio.Event()
        self.stopped.set()

    def mark_started(self) -> None:
        self.stopped.clear()
        self.started.set()

    def mark_stopped(self) -> None:
        self.started.clear()
        self.stopped.set()

    async def wait_until_finished(
        self, start_grace: float = 1.5, settle: float = 0.5, max_wait: float = 10.0
    ) -> None:
        """Wait for queued speech to start (briefly) and then play out."""
        try:
            async with asyncio.timeout(max_wait):
                while True:
                    try:
                        await asyncio.wait_for(self.started.wait(), start_grace)
                    except TimeoutError:
                        return
                    await self.stopped.wait()
                    start_grace = settle  # a short pause between sentences is not the end
        except TimeoutError:
            return


@dataclass
class CallSession:
    call_id: str
    log_id: str
    parent_context: dict
    rescheduled_earlier_today: bool = False
    accepted_metrics: dict[str, dict] = field(default_factory=dict)
    dynamic_reschedule: dict | None = None
    voicemail: bool = False
    assistant_failed: bool = False  # the call broke down on our side
    transcript: list[str] = field(default_factory=list)
    last_assistant_text: str = ""
    speech: SpeechState = field(default_factory=SpeechState)
    # Within one model turn: answers still being recorded, and whether a reply must follow them.
    open_tools: int = 0
    reply_due: bool = False
    reply_emptied: bool = False  # the spoken guard dropped all the model wrote
    fixed_reply: bool = False  # our lines answer this turn, not the model's words
    tools_called: dict[str, dict] = field(default_factory=dict)  # by the reply being written
    talk: Talk = field(default_factory=Talk)  # what `bounded` remembers of the call
    # What happened in the order it happened: `bounded.verified` reads it, so that a "yes" counts
    # only for a question that had been heard out when the parent began to answer.
    timeline: list[tuple[str, str]] = field(default_factory=list)
    # Wired up by the call lifecycle.
    hang_up: Callable[[], Awaitable[object]] = _noop
    stop: Callable[[], Awaitable[object]] = _noop
    _heard: list[str] = field(default_factory=list)

    @property
    def parent_id(self) -> str | None:
        return self.parent_context.get("id")

    def add_line(self, role: str, text: str) -> None:
        if text and text.strip():
            self.transcript.append(f"{role}: {' '.join(text.split())}")

    async def on_user_text(self, text: str) -> bool:
        """Record what the callee said. False means it was a recording: ignore it."""
        if self.voicemail:
            return False
        self.add_line("User", text)
        self.timeline.append((PARENT, " ".join(text.split())))
        if len(self._heard) < VOICEMAIL_CHECK_UTTERANCES:
            self._heard.append(text)
            if is_carrier_recording(" ".join(self._heard)):
                self.voicemail = True
                await self.hang_up()
                await self.stop()
                return False
        return True


class UserTranscriptTap(FrameProcessor):
    """Copies final user transcripts into the session, whichever way they travel, and notes when
    the parent begins to speak."""

    def __init__(self, session: CallSession, **kwargs):
        super().__init__(**kwargs)
        self._session = session

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and frame.text.strip():
            if not await self._session.on_user_text(frame.text):
                return
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            self._session.timeline.append((BEGAN, ""))
        elif isinstance(frame, HeardNothing):
            self._session.timeline.append((NOTHING, ""))
        await self.push_frame(frame, direction)


class BotSpeechTap(FrameProcessor):
    """Sits after the audio output to see when playback starts and stops, and what was played to
    its end."""

    def __init__(self, session: CallSession, **kwargs):
        super().__init__(**kwargs)
        self._session = session
        self._speech = session.speech

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, BotStartedSpeakingFrame):
            self._speech.mark_started()
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._speech.mark_stopped()
        elif isinstance(frame, PlayedOut):
            self._session.timeline.append((PLAYED, frame.text))
        await self.push_frame(frame, direction)


class SpokenTextTracker:
    """LLM service mixin: knows what the current model turn has written.

    Tool handlers run right after the text is emitted, so reading it here avoids racing
    the rest of the pipeline. Where the model's words go straight to the parent, this is also
    what was said.
    """

    session: CallSession
    turn_text: str = ""
    records_speech: bool = True  # False where a spoken guard follows: it knows what was said

    async def push_frame(self, frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM):
        if isinstance(frame, LLMFullResponseStartFrame):
            self.turn_text = ""
        elif (
            isinstance(frame, (LLMTextFrame, TTSTextFrame))
            and direction == FrameDirection.DOWNSTREAM
        ):
            self.turn_text += frame.text
            if self.records_speech and self.turn_text.strip():
                self.session.last_assistant_text = self.turn_text.strip()
        await super().push_frame(frame, direction)
