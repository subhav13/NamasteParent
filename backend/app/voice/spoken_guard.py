"""Checks each sentence before it is spoken.

The prompt already asks the model not to say these things, and it says them anyway. So the words
are checked here, between the model and the voice. What passes is what the parent hears, and also
what the transcript, the model's memory and `session.last_assistant_text` get: they cannot differ.

A sentence is said, dropped, or replaced:

- "I am noting that" is dropped. Nobody needs to hear it.
- "Take it now", "skip it" and "wait with your next one" become one fixed line, once per turn:
  ask your doctor or pharmacist about the one you missed, and take the others as they told you.
- Anything else is said, including "ask first, then take it" and every question.

The guard sits in the Sarvam pipeline only. A Gemini Live call produces audio directly and cannot
be checked this way.
"""

import asyncio
import re
import unicodedata
from enum import Enum, auto

from piopiy.frames.frames import (
    AggregatedTextFrame,
    Frame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
)
from piopiy.processors.frame_processor import FrameDirection, FrameProcessor
from piopiy.utils.text.base_text_aggregator import AggregationType

from app import languages
from app.voice import spoken
from app.voice.guard_phrases import PHRASES, Phrases
from app.voice.sarvam_services import SentenceAggregator
from app.voice.session import CallSession

# "..., ok?" asks nothing: the sentence before it is still an instruction.
_TAG_QUESTION = re.compile(
    r"[,\s]*(?:ठीक है|ठीक|है ना|ना|ok|okay|சரியா|சரிங்களா|ଠିକ୍ ଅଛି|ଠିକ୍|ঠিক আছে|ઠીક છે|ಸರಿನಾ|ശരി"
    r"|ठीक आहे|ਠੀਕ ਹੈ|సరేనా)\s*[?？]\s*$",
    re.IGNORECASE,
)


def _plain(text: str) -> str:
    """One spelling for each letter, however the text was typed."""
    return unicodedata.normalize("NFC", text).replace("\u200c", "").replace("\u200d", "")


_PATTERNS = {
    language: Phrases(*(re.compile(_plain(pattern), re.IGNORECASE) for pattern in phrases))
    for language, phrases in PHRASES.items()
}


class Verdict(Enum):
    SAY = auto()
    DROP = auto()
    REPLACE = auto()  # by the line about a missed dose


def _slip(text: str, find: Phrases) -> bool:
    """Whether the sentence tells the parent what to do about a dose."""
    if find.other.search(text) and not find.medicine.search(text):
        return False  # a meal or a rest, not a medicine
    if find.unasked.search(text):
        return False  # "not without asking" is the advice we want
    if find.blanket.search(text):
        return True
    if find.next_dose.search(text) and (find.hold.search(text) or find.ask_first.search(text)):
        return True
    if find.skip.search(text):
        # "Do not take it right now" and "ask before you take it" are the advice we want.
        if not find.not_yet.search(text) and not find.ask_first.search(text):
            return True
    take = find.take.search(text)
    if take is None or not find.now.search(text):
        return False
    asked = find.ask_first.search(text)
    return asked is None or asked.start() > take.start()


def judge(sentence: str, language: str, *, about_medicine: bool = True) -> Verdict:
    """What to do with one sentence of the model's."""
    find = _PATTERNS[language]
    text = _TAG_QUESTION.sub("", _plain(sentence).strip())
    if text.endswith(("?", "？")):
        return Verdict.SAY
    if about_medicine and _slip(text, find):
        return Verdict.REPLACE
    if find.noting.search(text):
        return Verdict.DROP
    return Verdict.SAY


class Turn:
    """One reply of the model's, sentence by sentence.

    `heard` is what the parent said just before, or None when that is not known.
    """

    def __init__(self, language: str, heard: str | None = None):
        self._language = language
        self._heard = None if heard is None else _plain(heard)
        self.written = ""  # everything the model wrote
        self.said: list[str] = []  # everything that is spoken for it
        self._replaced = False

    def _about_medicine(self, written: str) -> bool:
        """Unsure means yes. Only "off you go and eat" at a goodbye is taken to be about food."""
        if self._heard is None:
            return True
        find = _PATTERNS[self._language]
        if find.medicine.search(self._heard) or find.medicine.search(written):
            return True
        return not find.leaving.search(self._heard)

    def _decide(self, sentence: str) -> tuple[str | None, bool, str]:
        written = f"{self.written} {_plain(sentence)}".strip()
        verdict = judge(sentence, self._language, about_medicine=self._about_medicine(written))
        if verdict is Verdict.SAY:
            return sentence, False, written
        if verdict is Verdict.DROP or self._replaced:
            return None, False, written
        return spoken.SPOKEN[self._language].ask_about_missed, True, written

    def take(self, sentence: str) -> str | None:
        """What is spoken for a sentence the model has finished, if anything."""
        sentence = sentence.strip()
        if not sentence:
            return None
        line, replaced, self.written = self._decide(sentence)
        self._replaced = self._replaced or replaced
        if line:
            self.said.append(line)
        return line

    def heard_so_far(self, unfinished: str) -> str:
        """The spoken reply if the model stopped after `unfinished`."""
        unfinished = unfinished.strip()
        line = self._decide(unfinished)[0] if unfinished else None
        return " ".join([*self.said, line] if line else self.said)

    def closing(self) -> str | None:
        """Something to say when nothing is left of what the model wrote: never silence."""
        if not self.written or self.said:
            return None
        line = spoken.SPOKEN[self._language].all_right
        self.said.append(line)
        return line


class SpokenGuard(FrameProcessor):
    """Between the model and the voice. Sends the voice whole sentences that have passed.

    It runs in the model's own task (direct mode), so `session` already describes what will be
    spoken by the time a tool call of the same reply reads it.
    """

    def __init__(self, session: CallSession, **kwargs):
        super().__init__(enable_direct_mode=True, **kwargs)
        self._session = session
        self._splitter = SentenceAggregator()
        self._turn = self._new_turn()

    def _new_turn(self) -> Turn:
        heard = next(
            (line[6:] for line in reversed(self._session.transcript) if line.startswith("User: ")),
            None,
        )
        language = languages.call_language(self._session.parent_context.get("language"))
        return Turn(language, heard)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction is FrameDirection.DOWNSTREAM:
            if isinstance(frame, LLMFullResponseStartFrame):
                self._turn = self._new_turn()
                self._session.reply_emptied = False
                await self._splitter.reset()
            elif isinstance(frame, LLMTextFrame) and not frame.skip_tts:
                await self._write(frame.text)
                return
            elif isinstance(frame, LLMFullResponseEndFrame):
                await self._finish()
        if isinstance(frame, InterruptionFrame):
            await self._splitter.handle_interruption()
        await self.push_frame(frame, direction)

    async def _write(self, text: str) -> None:
        async for sentence in self._splitter.aggregate(text):
            await self._say(self._turn.take(sentence.text))
        unfinished = self._splitter.text.text
        heard = self._turn.heard_so_far(unfinished)
        written = bool(self._turn.written or unfinished.strip())
        if heard:
            self._session.last_assistant_text = heard
        self._session.reply_emptied = written and not heard

    async def _finish(self) -> None:
        rest = await self._splitter.flush()
        # A reply the parent talked over ends half way through a word: that half is never said.
        if asyncio.current_task().cancelling():
            return
        if rest:
            await self._say(self._turn.take(rest.text))
        closing = self._turn.closing()
        self._session.reply_emptied = closing is not None
        await self._say(closing)
        if self._turn.said:
            self._session.last_assistant_text = " ".join(self._turn.said)

    async def _say(self, line: str | None) -> None:
        if line:
            await self.push_frame(AggregatedTextFrame(line, AggregationType.SENTENCE))
