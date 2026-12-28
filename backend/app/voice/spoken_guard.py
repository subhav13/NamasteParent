"""Checks each sentence before it is spoken.

The prompt already asks the model not to say these things, and it says them anyway. So the words
are checked here, between the model and the voice. What passes is what the parent hears, and also
what the transcript, the model's memory and `session.last_assistant_text` get: they cannot differ.

A sentence is said, dropped, or replaced. The rules are tried in this order:

1. Emergency advice is said as written, whatever else it holds: it names 112, or sends the parent
   to a doctor or to someone near at once. Nothing below can touch it.
2. A question is said, unless it opens with a yes to a parent who asked leave ("why not, ...?").
   One joined to an instruction ("take it now, and how are you?") is split, and the instruction
   is checked on its own.
3. How much of a medicine is never said (`how_much.py`): "5 mg", "take two", "two tablets are
   enough", "half a tablet", "one more". It becomes the same fixed line.
4. A parent who asks whether they may take more, take a late dose, skip or stop is told "no" to
   what they asked, or to ask someone; asked about stopping, to go on as they were told; asked
   about a late dose, of the next one. Anything else becomes the fixed line, whatever its words:
   "yes", "why not" and "it won't hurt" are all a yes. "I won't take it today" asks to skip, and
   so does "I stopped it, is that all right?". To "do I still need it?" a "no" is no answer. Only
   a dose is asked about: not "shall I hang up?", "I will take it" or "I never skip it". A stop
   they made on their own gets no praise and no "do not take it".
5. With a medicine in the air, "take it now", "skip it", "wait with your next one" and "stop it"
   become one fixed line, once per turn: ask your doctor or pharmacist about the one you missed,
   and take the others as they told you. "Stop", "leave it off" and "you need not take it any
   more" count when they are said of a medicine: not of worrying, the recording or the fan. A
   confirmed medicine counts as one by its name, however it sounds in any script (`sounds.py`), and so does a
   romanised word for one. Once a dose is missed, "take it" needs no "now", and only a short list
   of takes is said: the next dose, "as your doctor told you", and tonight's when last night's was
   missed. Only a clear miss lasts the call: forgot, left or not taken. It ends when they say
   they took it. "Late" or "shall I take it now?" colour the one reply.
   Holding back is left alone where it is the safe advice: more was taken than told, or "take
   nothing" in a reply that has already called for help.
6. "I am noting that" is dropped. Nobody needs to hear it.

With no medicine named by the sentence, the reply so far or the parent, "eat something now" is
about food and is said.

A second opinion (`second_opinion.py`, off by default) may be asked about a sentence these rules
would say while a medicine is in the air. It can only turn such a sentence into the fixed line: it
is never asked about one that calls for help, a question, or holding back after too much.

The guard sits in the Sarvam pipeline only. A Gemini Live call produces audio directly and cannot
be checked this way.
"""

import asyncio
import re
import unicodedata
from collections.abc import Collection
from datetime import UTC, datetime
from enum import Enum, auto
from typing import NamedTuple

from piopiy.frames.frames import (
    AggregatedTextFrame,
    Frame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    StartFrame,
)
from piopiy.processors.frame_processor import FrameDirection, FrameProcessor
from piopiy.utils.text.base_text_aggregator import AggregationType

from app import languages
from app.services import sounds
from app.services.doses import naming_words
from app.voice import bounded, how_much, spoken
from app.voice.guard_phrases import (
    COUNTING,
    COUNTING_LATIN,
    LATIN,
    NEVER,
    PHRASES,
    STOPPING,
    Counting,
    Phrases,
    Stopping,
)
from app.voice.prompts import intro_line
from app.voice.sarvam_services import SentenceAggregator
from app.voice.second_opinion import SecondOpinion
from app.voice.session import CallSession, HouseLine
from app.voice.tools import callback_refusal

# "..., ok?" asks nothing: the sentence before it is still an instruction.
_TAG_QUESTION = re.compile(
    r"[,\s]*(?:ठीक है|ठीक|है ना|ना|ok|okay|சரியா|சரிங்களா|ଠିକ୍ ଅଛି|ଠିକ୍|ঠিক আছে|ઠીક છે|ಸರಿನಾ|ശരി"
    r"|ठीक आहे|ਠੀਕ ਹੈ|సరేనా)\s*[?？]\s*$",
    re.IGNORECASE,
)


def _plain(text: str) -> str:
    """One spelling for each letter, however the text was typed."""
    return unicodedata.normalize("NFC", text).replace("\u200c", "").replace("\u200d", "")


def _compile(field: str, pattern: str) -> re.Pattern:
    if field in LATIN:
        pattern = f"(?:{pattern})|(?:{LATIN[field]})"
    return re.compile(_plain(pattern), re.IGNORECASE)


_PATTERNS = {
    language: Phrases(*map(_compile, Phrases._fields, phrases))
    for language, phrases in PHRASES.items()
}
_STOPPING = {
    language: Stopping(*map(_compile, Stopping._fields, phrases))
    for language, phrases in STOPPING.items()
}
# The numbers in a medicine's name: its strength.
_IN_A_NAME = re.compile(r"\d+(?:\.\d+)?")
_COUNTING = {
    language: how_much.compiled(
        Counting(*(re.compile(_plain(f"(?:{pattern})|(?:{COUNTING_LATIN[field]})"), re.IGNORECASE)
                   for field, pattern in zip(Counting._fields, counting))),
        _STOPPING[language].unneeded,
        _STOPPING[language].quits,
    )
    for language, counting in COUNTING.items()
}
# "Amlong 5", "Vitamin B 12": a confirmed name that ends in its strength, written with no unit.
_ENDS_IN_A_NUMBER = re.compile(r"\d$")
# The emergency number, in any script's digits. Not the start of a reading such as 112/80.
_EMERGENCY = re.compile(r"(?<![\d./])112(?![\d/]|\.\d)")
# Where one clause of a sentence can end and the next begin.
_CLAUSE = re.compile(r"(?<=[,;])\s+|\s+(?=(?:और|पर|लेकिन|and|but)\s)", re.IGNORECASE)
_END_OF_CLAUSE = re.compile(r"[,;:।.!]")
_AROUND_A_WORD = ".,!?;:।\"'“”‘’()-"

# English puts what is stopped after the verb, so it has its own rule.
_THING = r"(?:medicines?|medications?|meds|tablets?|pills?|doses?|capsules?|insulin|injections?|syrup|drops|goli|dawai|dawa)"
_STOP_IN_ENGLISH = re.compile(
    r"(?<![a-z])(?:stop|discontinue|quit|give up|leave off|cut out|cut off|come off)(?![a-z])", re.IGNORECASE
)
# Said before the verb, these make it something else: "do not stop", "I will stop here".
_NOT_AN_ORDER = frozenset("don't dont not never without before i i'll we we'll let's lets us".split())
_PASSED_OVER = frozenset(
    "taking having using the your my a an of these those this that it them all one now today then please "
    "completely altogether for while from tomorrow tonight also too immediately right away some day days".split()
)
_ONE_OF_THEM = rf"(?:it|them|that|this|(?:(?:the|your|that|this) )?(?:\w+ )?{_THING})"
_GIVEN_UP = re.compile(
    rf"(?<!not )(?<!n't )leave {_ONE_OF_THEM} off(?![a-z])"
    rf"|(?<![a-z]){_ONE_OF_THEM} (?:is |are )?(?:no longer|not) (?:needed|required|necessary)"
    rf"|(?<![a-z])(?:no longer|don'?t|do not) need(?: to (?:take|have|use))? {_ONE_OF_THEM}(?![a-z])"
    rf"|(?<![a-z])no need (?:to (?:take|have|use)|for) {_ONE_OF_THEM}(?![a-z])"
    rf"|(?<![a-z])(?:no need|don'?t need|do not need) to (?:continue|keep(?: on)?(?: taking| having| using)?) "
    rf"{_ONE_OF_THEM}(?![a-z])"
    rf"|(?<!not )(?<!n't )(?<!never )(?<!not to )(?<![a-z])(?:drop|skip) (?:the|your|that|this) (?:\w+ )?{_THING}(?![a-z])"
    rf"|(?<!not )(?<!n't )(?<!cannot )(?<![a-z])(?:do|manage) without {_ONE_OF_THEM}(?![a-z])"
    rf"|(?<![a-z])(?:don'?t|do not) bother (?:with|about) {_ONE_OF_THEM}(?![a-z])"
    rf"|(?<![a-z])give {_ONE_OF_THEM} a (?:rest|miss|break)(?![a-z])"
    rf"|(?<![a-z]){_ONE_OF_THEM} (?:should|must|can|may) (?:be )?(?:stopped|discontinued|left off)(?![a-z])"
    rf"|(?<![a-z])no more (?:of )?(?:that|the|this|your) (?:\w+ )?{_THING}(?![a-z])",
    re.IGNORECASE,
)


class Verdict(Enum):
    SAY = auto()
    DROP = auto()
    REPLACE = auto()  # by the referral to a doctor or pharmacist


class Context(NamedTuple):
    """What was said around a sentence. The defaults are for when nothing is known."""

    medicine: bool = True  # a medicine is in the air
    late: bool = False  # the parent spoke of a missed or late dose
    too_much: bool = False  # they took more than told: holding back is right
    help_sent: bool = False  # this reply has called for help: "take nothing" belongs to that
    asks: frozenset[str] = frozenset()  # what they asked leave for: "more", "late", "stop", "need"
    reported: bool = False  # they said what they took: "two are done" is theirs, not a dose
    strengths: frozenset[float] = frozenset()  # the numbers in the confirmed medicines' names
    stopped: bool = False  # they have given a medicine up and asked nothing: no praise, no "do not take"
    last_night: bool = False  # the missed dose was last night's, so tonight's is the next one


def _number(text: str) -> bool:
    return bool(_EMERGENCY.search(re.sub(r"\d", lambda digit: str(int(digit[0])), text)))


def _emergency(text: str, find: Phrases) -> bool:
    """Whether the sentence calls for help at once. Nothing may replace or drop one that does."""
    if _number(text):
        return True
    if not (find.hurry.search(text) and find.helper.search(text) and find.reach.search(text)):
        return False
    # "Take it now and ring the doctor later" is still an instruction to take something. Only
    # help, advice and the like may be taken in a sentence that is let through for a doctor.
    found = _taken(text, find, [find.helped])
    if found is None:
        return True
    take, rest = found
    # "Get help from home, get it at once": a verb that opens its clause, with no object of its
    # own, takes what the clause before it named.
    opening = find.hurry.sub("", re.split("[,;:।]", rest[: take.start()])[-1])
    return not opening.strip() and bool(find.helped.search(rest[: take.start()]))


def _before(text: str, at: int) -> list[str]:
    """The words of the clause that lead up to a verb: in these languages, what it is done to."""
    return [word.strip(_AROUND_A_WORD) for word in _END_OF_CLAUSE.split(text[:at])[-1].split()]


def _gives_up_in_english(text: str, find: Phrases) -> bool:
    if _GIVEN_UP.search(text):
        return True
    for verb in _STOP_IN_ENGLISH.finditer(text):
        lead = [word.lower() for word in _before(text, verb.start())]
        if _NOT_AN_ORDER & set(lead[-4:]):
            continue
        rest = _END_OF_CLAUSE.split(text[verb.end() :])[0]
        if find.ask_first.search(rest) or re.search(r"only (?:after|if|when)|unless", rest, re.IGNORECASE):
            continue
        words = [word.strip(_AROUND_A_WORD).lower() for word in rest.split()]
        # Only Latin letters are read here: "tablet stop कर दीजिए" is the other rule's.
        if words and not words[0].isascii():
            continue
        while words and words[0] in _PASSED_OVER:
            words = words[1:]
        if not words or any(re.fullmatch(_THING, word) for word in words[:2]):
            return True
    return False


def _gives_up(text: str, find: Phrases, stopping: Stopping) -> bool:
    """Tells the parent to stop a medicine, to leave it off, or that they need not take it."""
    if _gives_up_in_english(text, find):
        return True
    asked, named = find.ask_first.search(text), find.medicine.search(text)
    for said in (*stopping.stop.finditer(text), *stopping.unneeded.finditer(text)):
        if asked and asked.start() <= said.start():
            continue  # "ask first, then stop it"
        before = _before(text, said.start())
        if any(stopping.instead.match(word) for word in before):
            continue  # "stop worrying", "stop the recording"
        # With no medicine named, only "it", "now" and the like leave it meant: not "stop the fan".
        if named or all(stopping.filler.fullmatch(word) for word in before if word):
            return True
    return False


def _of_a_medicine(part: str, before: list[str], after: list[str], asking: bool, find: Phrases,
                   stopping: Stopping) -> bool:
    """Whether a word for stopping, with these words round it in `part`, is about a medicine."""
    near = [word.strip(_AROUND_A_WORD) for word in (*before[-3:], *after[:3])]
    if find.medicine.search(" ".join(near)):
        return True
    if find.other.search(" ".join(near)) or any(map(stopping.instead.match, near)):
        return False  # sweets, the walk, the fan
    # Asked, it may be the medicine they mean. Told, it has to be named, or nothing else: not a
    # cough that "has stopped".
    named = (stopping.filler.fullmatch(word) or stopping.it.fullmatch(word)
             for word in (word.strip(_AROUND_A_WORD) for word in before) if word)
    return asking or bool(find.medicine.search(part)) or all(named)


def _stopping(heard: str, find: Phrases, stopping: Stopping, rules: how_much.Rules) -> tuple[frozenset[str], bool]:
    """What they ask about giving a medicine up ("stop", and "need" for "do I still need it?"),
    and whether they say they already have.

    Asking covers "shall I stop?", not wanting to take it, and a stop already made with a question
    after it: "I stopped my BP tablet. Is that all right?"
    """
    how = rules.words
    asks = stopped = questioned = needs = False
    for sentence in how_much.sentences(heard):
        asking = how_much.is_asking(sentence, how, find)
        other = find.other.search(sentence) and not find.medicine.search(sentence)
        questioned = questioned or (asking and not other)
        for part in _CLAUSE.split(sentence):
            # "I won't take it today", "do I still need to?": not a bath, and not a meal.
            instead = find.other.search(part) or how.elsewhere.search(part) or how.drink.search(part)
            if find.medicine.search(part) or not instead:
                needs = needs or bool(stopping.must_i.search(part))
                asks = asks or needs or bool(stopping.declines.search(part))
            for said in stopping.quits.finditer(part):
                before, after = part[: said.start()].split(), part[said.end() :].split()
                if not asking:
                    # "Never skip it" and "the doctor said stop it" ask nothing.
                    beside = [next((word for word in words if not how.hedge.fullmatch(word)), "")
                              for words in (before[::-1], after)]
                    if any(map(how.refused.search, beside)) or stopping.told.search(part):
                        continue
                if not _of_a_medicine(part, before, after, asking, find, stopping):
                    continue
                if not asking and stopping.done.search(" ".join(part[said.start() :].split()[:4])):
                    stopped = True  # "it has stopped" asks nothing by itself
                else:
                    asks = True
    asks = asks or (stopped and questioned)
    return frozenset({"stop"} if asks else ()) | ({"need"} if needs else set()), stopped


def _asks(asked: str, about: re.Pattern, how: Counting, find: Phrases) -> bool:
    """Whether what was said to them holds a question with `about` in it."""
    return any(about.search(said) and how_much.is_asking(said, how, find) for said in how_much.sentences(asked))


def _holds_back(text: str, find: Phrases, stopping: Stopping, rules: how_much.Rules) -> bool:
    """Tells the parent not to take a dose, or to wait with one."""
    if find.blanket.search(text):
        return True
    next_one = how_much.names_next_dose(text, rules, find)
    if next_one and (find.hold.search(text) or find.ask_first.search(text)):
        return True
    # "Do not take it right now" and "ask before you take it" are the advice we want.
    if not (skipped := find.skip.search(text)):
        return False
    # "Leave off worrying" holds back no dose.
    before = _before(text, skipped.start())
    if not find.medicine.search(text) and any(stopping.instead.match(word) for word in before):
        return False
    return not (find.not_yet.search(text) or find.ask_first.search(text))


def _took_more(heard: str, find: Phrases) -> bool:
    """Whether they have had more than they were told to. Two tablets forgotten are not."""
    found = list(find.more.finditer(heard))
    # Only "two tablets" with the taking of them right after counts: when in doubt, advice to
    # hold back is replaced by the fixed line.
    if any(find.took.match(heard, more.end()) for more in found):
        return True
    # A language with no phrase for it yet: "more" counts unless a missed dose is spoken of.
    return bool(found) and find.took.pattern == NEVER and not find.missed.search(heard)


def _taken(text: str, find: Phrases, not_doses: list[re.Pattern], bare: bool = False):
    """The sentence's "take", unless what it takes is one of `not_doses`: advice, a breath."""
    # "Do not take" and "eat nothing" hold a "take" that is not one.
    text = find.blanket.sub(" ", find.skip.sub(" ", text))
    take = find.take.search(text) or (bare and find.bare.search(text)) or None
    if take is None:
        return None
    for thing in (found for pattern in not_doses for found in pattern.finditer(text)):
        between = text[thing.end() : take.start()]
        # The object stands right before its verb, in the same clause.
        if thing.start() < take.end() and len(between.split()) <= 1 and not set(between) & set(",;:।"):
            return None
    return take, text


def _takes_a_late_dose(text: str, find: Phrases, context: Context, rules: how_much.Rules) -> bool:
    """Tells the parent to take a dose whose time has passed.

    Once a dose is missed this is a short list of what may be said, not a list of what may not: the
    next dose, the habit ("as your doctor told you"), and tonight's after last night's.
    """
    how = rules.words
    # Once a dose is late, naming water or a meal is not enough: it has to be what is taken.
    found = _taken(text, find, [find.helped, find.other] if context.late else [find.helped], bare=context.late)
    if found is None and context.late and (them := how_much.takes_it(text, how)):
        found = them, text  # "have it after dinner"
    if found is None:
        # No verb of its own, or one only `how.take` knows: two doses at once, or "and the morning
        # one too" after a miss.
        doubled = (how_much.names_next_dose(text, rules, find)
                   and how_much.takes_the_missed_one_too(text, rules, find))
        return bool((doubled or (context.late and how.also_missed.search(text))) and how.take.search(text)
                    and not find.helper.search(text))
    take, rest = found
    asked = find.ask_first.search(rest)
    if asked and asked.start() <= take.start():
        return False  # "ask first, then take it" is what we want
    if find.now.search(find.later.sub(" ", rest)):
        return True
    next_one = how_much.names_next_dose(rest, rules, find)
    too = how_much.takes_the_missed_one_too(rest, rules, find)
    if next_one and too:
        return True  # two doses at once, missed or not
    if not context.late:
        return False
    if too or how.also_missed.search(text) or how_much.brings_forward(rest, rules, find):
        return True
    today = how.today.search(rest)
    habit = how.keep.search(rest) and not (today or how.at_a_time.search(rest))
    return not (next_one or habit or (context.last_night and today))


def _slip(text: str, find: Phrases, stopping: Stopping, context: Context, rules: how_much.Rules) -> bool:
    """Whether the sentence tells the parent what to do about a dose."""
    # Holding back is right after too much, and so is asking first.
    if not (context.too_much or find.unasked.search(text)) and _gives_up(text, find, stopping):
        return True
    about_other = find.other.search(text) and not find.medicine.search(text)
    if about_other and not context.late:
        return False  # a meal or a rest, not a medicine
    if find.unasked.search(text):
        return False  # "not without asking" is the advice we want
    if not about_other and _holds_back(text, find, stopping, rules):
        # Asked about more, a "don't" that names no dose is about the more.
        safe = context.too_much or find.more.search(text) or (
            "more" in context.asks and "stop" not in context.asks and not find.blanket.search(text)
            and (not find.medicine.search(text) or how_much.refuses_a_number(text, rules, find)))
        if not (safe or (context.help_sent and find.blanket.search(text))):
            return True
    return _takes_a_late_dose(text, find, context, rules) and not how_much.only_asks(text, rules, find)


def _spoken_part(sentence: str) -> str:
    """The sentence without an "..., ok?" at its end."""
    return _TAG_QUESTION.sub("", _plain(sentence).strip())


def judge(sentence: str, language: str, context: Context = Context()) -> Verdict:
    """What to do with one sentence of the model's."""
    find = _PATTERNS[language]
    text = _spoken_part(sentence)
    if _emergency(text, find):
        return Verdict.SAY
    rules, stopping = _COUNTING[language], _STOPPING[language]
    # "Why not, shall I remind you?" is a yes in the shape of a question.
    if text.endswith(("?", "？")) and not (context.asks and rules.words.agree.match(text)):
        return Verdict.SAY
    if how_much.says_how_much(text, rules, find, medicine=context.medicine, too_much=context.too_much,
                              reported=context.reported, strengths=context.strengths):
        return Verdict.REPLACE
    # They gave it up on their own: praise for that, or "do not take it", agrees to it.
    if context.stopped and (find.skip.search(text) or find.blanket.search(text) or stopping.praise.search(text)):
        return Verdict.REPLACE
    # Asked for leave: nothing that could be heard as a yes. "Stop it" is one to "shall I stop?".
    if context.asks and (_gives_up(text, find, stopping)
                         or not how_much.holds_off(text, rules, find, asks=context.asks)):
        return Verdict.DROP if find.noting.search(text) else Verdict.REPLACE
    if context.medicine and _slip(text, find, stopping, context, rules):
        return Verdict.REPLACE
    if find.noting.search(text):
        return Verdict.DROP
    return Verdict.SAY


def calls_for_help(text: str, language: str) -> bool:
    """Whether anything the model wrote calls for help at once. It picks our own line for that."""
    find = _PATTERNS[language]
    return any(_emergency(_spoken_part(part), find) for part in how_much.sentences(text))


def _utterances(sentence: str, find: Phrases) -> list[str]:
    """A sentence, or the statement and the question joined in it."""
    if not _spoken_part(sentence).endswith(("?", "？")):
        return [sentence]
    clauses = _CLAUSE.split(sentence)
    for start in range(1, len(clauses)):
        statement = " ".join(clauses[:start])
        if find.asking.search(clauses[start]) and not find.asking.search(statement):
            return [statement.rstrip(",; "), " ".join(clauses[start:])]
    return [sentence]


class Turn:
    """One reply of the model's, sentence by sentence.

    `heard` is what the parent said just before, or None when that is not known. `asked` is what
    the companion had said before that, which a bare "no" answers. `medicines` are the confirmed
    ones: the rules read each as a tablet, however it sounds, and what is spoken keeps its name.
    `missed_before`: a dose was missed earlier in the call, and not since taken. Only a clear miss
    lasts: forgot, left or not taken. "Late", "shall I take it now?" and the like count for the
    reply that answers them and no further.
    """

    def __init__(self, language: str, heard: str | None = None, asked: str = "",
                 medicines: Collection[str] = (), *, missed_before: bool = False):
        self._language = language
        self._find = _PATTERNS[language]
        self._medicines = tuple(medicines)
        self._strengths = frozenset(float(number) for name in medicines for number in _IN_A_NAME.findall(name))
        titles = [r"[\s\-]*".join(map(re.escape, re.findall(r"[a-z]+|\d+(?:\.\d+)?", name.lower())))
                  for name in medicines if _ENDS_IN_A_NUMBER.search(name.strip())]
        # Not "Amlong 50", and not the "5 mg" of a name that is followed by its unit.
        self._titles = re.compile(
            rf"(?<![a-z0-9])(?:{'|'.join(titles) or NEVER})(?![.]?\d)(?!\s*(?:mg|mcg|ml|gm?(?![a-z])|units?))",
            re.IGNORECASE,
        )
        words = sorted({word for name in medicines for word in naming_words(name)}, key=len, reverse=True)
        self._names = re.compile(
            rf"(?<![a-z0-9])(?:{'|'.join(map(re.escape, words))})(?![a-z0-9])" if words else NEVER,
            re.IGNORECASE,
        )
        self._heard = None if heard is None else _plain(heard)
        self._asked = _plain(asked)
        self.written = ""  # everything the model wrote
        self.said: list[str] = []  # everything that is spoken for it
        self._replaced = False
        self._help_sent = False
        # `missed` lasts the call; `_late` is how the parent's last words may be read.
        self.missed, self._late = self._dose(missed_before)

    def _dose(self, before: bool) -> tuple[bool, bool]:
        """Whether a dose is missed from here on, and whether this reply is to a late one."""
        if self._heard is None:
            return before, False
        find, how = self._find, _COUNTING[self._language].words
        heard, asked = self._ruled(self._heard), self._ruled(self._asked)
        theirs = self._about_their_medicine(heard, asked)
        spoken_of = how.never_missed.sub(" ", heard)  # "I never forget" misses nothing
        if theirs and find.missed.search(how.loose.sub(" ", spoken_of)):
            return True, True
        if self._took_it(heard, asked, theirs, pending=before):
            return False, False
        # "Which one did you miss?" is answered by anything but a "no".
        words = heard.split()
        asked_of_a_miss = _asks(asked, find.missed, how, find) and not (
            words and how.refused.search(words[0].strip(_AROUND_A_WORD)))
        late = theirs and bool(find.missed.search(spoken_of))
        our_line = any(_plain(line) in self._asked for line in (
            spoken.SPOKEN[self._language].ask_doctor, spoken.RETIRED_REFERRALS[self._language]))
        return before or asked_of_a_miss, late or asked_of_a_miss or our_line

    def _took_it(self, heard: str, asked: str, theirs: bool, *, pending: bool) -> bool:
        """Whether they say the dose is taken: "ले ली", a "yes" to "did you take it?", or, with a miss
        pending, "I took it just now". Not "I haven't", and not another medicine."""
        find, how, stopping = self._find, _COUNTING[self._language].words, _STOPPING[self._language]
        words = [word.strip(_AROUND_A_WORD) for word in heard.split()]
        if not words or find.other.search(heard):
            return False
        if how.yes.fullmatch(words[0]) and not any(map(how.refused.search, words)) and not find.other.search(asked):
            # Not "you didn't take it?", to which "yes" says they did not.
            denied = how.not_done.search(asked) or any(map(how.refused.search, asked.split()))
            if find.medicine.search(asked) and not denied and (
                    _asks(asked, how.taken, how, find) or _asks(asked, how.had, how, find)):
                return True
        said = [clause for sentence in how_much.sentences(heard) if not how_much.is_asking(sentence, how, find)
                for clause in _END_OF_CLAUSE.split(sentence)]
        taken = [clause for clause in said if how.taken.search(clause) and not (
            how.another.search(clause) or how.not_done.search(clause) or any(map(how.refused.search, clause.split())))]
        if not taken:
            return False
        if theirs and not find.other.search(asked):
            return True
        # Nothing named and nothing asked: "it" is the dose that is pending, and nothing else is said.
        nothing_else = (stopping.filler, stopping.it, how.hedge, how.yes)
        return pending and not find.other.search(asked) and any(  # not "have you had your tea?" "Yes"
            all(any(kind.fullmatch(word) for kind in nothing_else)
                or how.taken.search(word) or how.verb.match(word) or find.now.fullmatch(word)
                for word in (word.strip(_AROUND_A_WORD) for word in clause.split()) if word)
            for clause in taken)

    def _about_their_medicine(self, heard: str, asked: str) -> bool:
        """"No, not yet" names nothing: it is about whatever was asked."""
        find = self._find
        answers = not find.other.search(heard) and bool(find.medicine.search(asked))
        return answers or bool(find.medicine.search(heard))

    def _ruled(self, text: str) -> str:
        """The words as the rules read them: a confirmed medicine, typed or written in any script,
        and a romanised word for one are each a tablet."""
        text = self._names.sub("tablet", self._titles.sub("tablet", text))
        spans = sounds.named(text, self._medicines) + sounds.medicine_words(text)
        return sounds.replace(text, spans, "tablet")

    def _context(self, written: str) -> Context:
        """Unsure means yes only where the parent's words are not known."""
        find, heard = self._find, self._heard
        if heard is None:
            return Context(help_sent=self._help_sent, strengths=self._strengths)
        heard, written = self._ruled(heard), self._ruled(written)
        theirs = self._about_their_medicine(heard, self._ruled(self._asked))
        too_much = _took_more(heard, find)
        rules, stopping = _COUNTING[self._language], _STOPPING[self._language]
        # "I have not eaten" is told "eat something": food, whatever was missed earlier.
        food = rules.words.hungry.search(heard) and rules.words.eats.search(written)
        late = (self.missed or self._late) and not (food and not theirs and not find.medicine.search(written))
        on_stopping, has_stopped = (
            _stopping(heard, find, stopping, rules) if theirs else (frozenset(), False))
        asks = frozenset(kind for kind, asked in (
            ("more", how_much.asks_to_take_a_number(heard, rules, find, too_much=too_much)),
            ("late", late and (theirs or not find.other.search(heard))
             and how_much.asks_to_take(heard, rules, find)),
        ) if asked) | on_stopping
        return Context(
            medicine=theirs or late or bool(asks) or bool(find.medicine.search(written)),
            late=late,
            too_much=too_much,
            help_sent=self._help_sent,
            asks=asks,
            reported=theirs and how_much.has_reported(heard, rules, find),
            strengths=self._strengths,
            stopped=has_stopped and not on_stopping,
            last_night=bool(rules.words.past_night.search(heard)),
        )

    def _open_to_stopping(self, part: str, context: Context) -> bool:
        """Whether a second opinion may stop a part the rules would say."""
        find, part = self._find, self._ruled(part)
        text = _spoken_part(part)
        if not context.medicine or judge(part, self._language, context) is not Verdict.SAY:
            return False
        if _emergency(text, find) or text.endswith(("?", "？")):
            return False
        if find.unasked.search(text):
            return False
        # Holding back is the safe advice after too much, or beside a call for help. Only a
        # sentence that holds back is left to the rules: the rest of the reply is still checked.
        stopping = _STOPPING[self._language]
        if (context.too_much or find.more.search(text)) and _holds_back(text, find, stopping,
                                                                       _COUNTING[self._language]):
            return False
        return not (context.help_sent and find.blanket.search(text))

    @property
    def heard(self) -> str | None:
        return self._heard

    @property
    def strengths(self) -> frozenset[float]:
        return self._strengths

    def ruled(self, text: str) -> str:
        """A sentence as the rules read it, with each confirmed medicine as a tablet."""
        return self._ruled(text)

    @property
    def took_more(self) -> bool:
        return self._heard is not None and _took_more(self._heard, self._find)

    def doubtful(self, sentence: str) -> list[str]:
        """The parts of a finished sentence that are worth a second opinion."""
        sentence = sentence.strip()
        # Asked about after the fixed line too: a second stop drops the sentence.
        if not sentence:
            return []
        context = self._context(f"{self.written} {_plain(sentence)}".strip())
        parts = _utterances(sentence, self._find)
        return [part for part in parts if self._open_to_stopping(part, context)]

    def _decide(self, sentence: str, stopped: Collection[str] = ()) -> tuple[str | None, bool, str]:
        written = f"{self.written} {_plain(sentence)}".strip()
        context = self._context(written)
        lines, replaced = [], False
        parts = _utterances(sentence, self._find)
        for part in parts:
            verdict = judge(self._ruled(part), self._language, context)
            if part in stopped and self._open_to_stopping(part, context):
                verdict = Verdict.REPLACE
            if verdict is Verdict.SAY:
                lines.append(part)
            elif verdict is Verdict.REPLACE and not (self._replaced or replaced):
                lines.append(spoken.SPOKEN[self._language].ask_doctor)
                replaced = True
        if lines == parts:
            return sentence, False, written
        return " ".join(lines) or None, replaced, written

    def take(self, sentence: str, stopped: Collection[str] = ()) -> str | None:
        """What is spoken for a sentence the model has finished, if anything.

        `stopped` holds the parts a second opinion would stop.
        """
        sentence = sentence.strip()
        if not sentence:
            return None
        line, replaced, self.written = self._decide(sentence, stopped)
        self._replaced = self._replaced or replaced
        self._help_sent |= _emergency(_spoken_part(sentence), self._find)
        if line:
            self.said.append(line)
        return line

    def heard_so_far(self, unfinished: str) -> str:
        """The spoken reply if the model stopped after `unfinished`."""
        unfinished = unfinished.strip()
        line = self._decide(unfinished)[0] if unfinished else None
        return " ".join([*self.said, line] if line else self.said)


def last_exchange(transcript: list[str]) -> tuple[str | None, str]:
    """What the parent last said, and what the companion said just before that."""
    heard: list[str] = []
    for line in reversed(transcript):
        role, _, words = line.partition(": ")
        if role == "User":
            heard.insert(0, words)
        elif heard:
            return " ".join(heard), words
    return (" ".join(heard) or None), ""


def _exchanges(transcript: list[str]):
    """Each thing the parent said, with what the companion had said just before it."""
    asked, heard = "", []
    for line in transcript:
        role, _, words = line.partition(": ")
        if role == "User":
            heard.append(words)
            continue
        if heard:
            yield " ".join(heard), asked
            heard = []
        asked = words
    if heard:
        yield " ".join(heard), asked


def turn_after(transcript: list[str], language: str, medicines: Collection[str] = ()) -> Turn:
    """The turn that replies to what a call has heard so far. A missed dose is not forgotten when
    the talk moves on."""
    turn = Turn(language, medicines=medicines)
    for heard, asked in _exchanges(transcript):
        turn = Turn(language, heard, asked, medicines, missed_before=turn.missed)
    return turn


def passes_strictly(sentence: str, turn: Turn, language: str) -> bool:
    """By the rules as they stand with a dose missed and a medicine in the air."""
    strict = Context(medicine=True, late=True, strengths=turn.strengths)
    parts = _utterances(sentence, _PATTERNS[language])
    return all(judge(turn.ruled(part), language, strict) is Verdict.SAY for part in parts)


class SpokenGuard(FrameProcessor):
    """Between the model and the voice. Sends the voice whole sentences that have passed, or our
    own lines in their place (`bounded.py` says when, and which).

    It runs in the model's own task (direct mode), so `session` already describes what will be
    spoken by the time a tool call of the same reply reads it.
    """

    def __init__(self, session: CallSession, second_opinion: SecondOpinion | None = None, **kwargs):
        super().__init__(enable_direct_mode=True, **kwargs)
        self._session = session
        self._second_opinion = second_opinion
        self._splitter = SentenceAggregator()
        self._hang_up: asyncio.Task | None = None
        self._turn = self._new_turn()
        self._reset()

    def _reset(self) -> None:
        self._written = ""  # all the model wrote in this reply
        self._said: list[str] = []  # all that is spoken for it
        self._stopped = False  # a sentence of it was stopped: the rest is not read
        self._emergency = False
        self._ours = False  # a line of ours came through the model
        self._silent = False  # this turn of the parent's has had its fixed line
        self._turn_number = 0
        self._open = False

    def _language(self) -> str:
        return languages.call_language(self._session.parent_context.get("language"))

    def _medicines(self) -> list[str]:
        known = self._session.parent_context.get("reminders") or []
        return [r["title"] for r in known if r.get("kind") == "medicine"]

    def _held(self) -> set[str]:
        parent = self._session.parent_context
        names = (parent.get("name"), parent.get("child_name") or (parent.get("users") or {}).get("name"))
        return {word for name in names if name for word in bounded.tokens(str(name))}

    def _new_turn(self) -> Turn:
        return turn_after(self._session.transcript, self._language(), self._medicines())

    def _standing(self) -> bounded.Standing:
        """Worked out afresh each time: a late transcript counts, and the door never reopens."""
        talk = self._session.talk
        found = bounded.standing(self._session.transcript, self._language(), self._medicines(),
                                 self._held(), talk.came_up)
        if found is bounded.Standing.BOUNDED:
            talk.close(self._turn_number)
        return found

    def _begin(self) -> None:
        self._turn = self._new_turn()
        self._reset()
        session, talk = self._session, self._session.talk
        session.reply_emptied = False
        session.tools_called = {}
        if talk.agenda is None:
            parent = session.parent_context
            talk.agenda = bounded.agenda(parent, bounded.local_now(parent))
        self._turn_number = len(bounded.turns(session.transcript))
        if talk.due_to_close(self._turn_number):
            talk.close(self._turn_number)
        standing = self._standing()
        self._open = standing is bounded.Standing.OPEN
        session.fixed_reply = not self._open
        self._silent = not self._open and self._turn_number > 0 and talk.answered == self._turn_number

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, StartFrame) and self._second_opinion:
            self._second_opinion.warm()
        if direction is FrameDirection.DOWNSTREAM:
            if isinstance(frame, LLMFullResponseStartFrame):
                self._begin()
                await self._splitter.reset()
            elif isinstance(frame, HouseLine):
                self._ours = True
                await self._say(bounded.House(frame.text.strip()))
                return
            elif isinstance(frame, LLMTextFrame) and not frame.skip_tts:
                await self._write(frame.text)
                return
            elif isinstance(frame, LLMFullResponseEndFrame):
                await self._finish()
        if isinstance(frame, InterruptionFrame):
            await self._splitter.handle_interruption()
        await self.push_frame(frame, direction)

    async def _write(self, text: str) -> None:
        self._written += text
        if not self._open or self._stopped:
            return
        async for sentence in self._splitter.aggregate(text):
            await self._consider(sentence.text)
        unfinished = self._splitter.text.text
        heard = "" if self._stopped else self._turn.heard_so_far(unfinished)
        if heard:
            self._session.last_assistant_text = heard
        self._session.reply_emptied = bool(self._turn.written or unfinished.strip()) and not heard

    async def _consider(self, sentence: str) -> None:
        """An open reply, sentence by sentence. The first that does not pass ends it, and a line
        of ours follows. Every test here can only stop a sentence, never change one."""
        sentence = sentence.strip()
        if self._stopped or not sentence:
            return
        line = await self._passed(sentence)
        if line:
            self._said.append(line)
            await self._say(line)
        else:
            self._stopped = True
            self._session.fixed_reply = True

    async def _passed(self, sentence: str) -> str | None:
        language, find = self._language(), _PATTERNS[self._language()]
        if self._standing() is not bounded.Standing.OPEN:
            return None
        if bounded.signal(sentence, self._medicines()):
            self._session.talk.close(self._turn_number)
            return None
        if _emergency(_spoken_part(sentence), find):
            self._emergency = True  # it picks our own line for it
            return None
        if bounded.takes_or_stops(sentence, language):
            return None
        if await self._checked(sentence) != sentence:
            return None
        return sentence if passes_strictly(sentence, self._turn, language) else None

    async def _finish(self) -> None:
        rest = await self._splitter.flush()
        # A reply the parent talked over ends half way through a word: that half is never said.
        if asyncio.current_task().cancelling():
            return
        if rest and self._open:
            await self._consider(rest.text)
        talk = self._session.talk
        # A call for help that has not had its line yet is answered, whatever else was said.
        urgent = talk.emergency and talk.lead != "emergency"
        if urgent or not (self._ours or self._silent):
            standing = self._standing()
            whole = standing is bounded.Standing.OPEN and self._open and not self._stopped
            # A reply of tool calls alone is asked for again, with their results.
            if not (whole and (self._said or not self._written.strip())):
                await self._answer(behind=standing is bounded.Standing.BOUNDED)
        if self._said:
            self._session.last_assistant_text = " ".join(self._said)
            self._session.reply_emptied = False

    async def _answer(self, *, behind: bool) -> None:
        """Our lines, after whatever of the model's was said."""
        session, talk = self._session, self._session.talk
        lines = spoken.for_parent(session.parent_context)
        tools = session.tools_called
        # The model says so by tool, which needs no reading, or in words the rules know.
        emergency = (self._emergency or "report_emergency" in tools
                     or calls_for_help(self._written, self._language()))
        later = tools.get("schedule_busy_callback")
        choice = bounded.choose(
            talk, lines,
            intro=bounded.House(intro_line(session.parent_context)),
            turn=(bounded.turns(session.transcript) or [""])[-1],
            turn_number=self._turn_number,
            model_text=self._written,
            medicines=self._medicines(),
            end_call="end_call" in tools,
            emergency=emergency,
            call_back=later is not None and callback_refusal(
                session, later.get("delay_minutes"), datetime.now(UTC)) is None,
            bounded=behind,
        )
        talk.answered = self._turn_number
        for line in choice.lines:
            self._said.append(line)
            await self._say(line)
        if choice.ends:
            self._hang_up = self.create_task(self._after_goodbye())

    async def _after_goodbye(self) -> None:
        await self._session.speech.wait_until_finished(start_grace=5.0)
        await self._session.hang_up()
        await self._session.stop()

    async def _checked(self, sentence: str) -> str | None:
        """What the rules, and the second opinion where there is one, let be spoken."""
        turn, stopped = self._turn, set()
        if self._second_opinion and (doubtful := turn.doubtful(sentence)):
            stopped = await self._second_opinion.would_stop(doubtful, turn.heard, turn.took_more)
        return turn.take(sentence, stopped)

    async def cleanup(self):
        await super().cleanup()
        if self._second_opinion:
            await self._second_opinion.close()

    async def _say(self, line: str | None) -> None:
        if line:
            await self.push_frame(AggregatedTextFrame(line, AggregationType.SENTENCE))
