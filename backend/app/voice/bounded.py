"""Once a medicine comes up in a call, what the parent hears is ours.

A check built from phrase lists says what a reply means, and a word it does not list falls on the
wrong side: six reviews each found new ways past one. So nothing here decides what a reply means.

    OPEN      the model may answer, sentence by sentence, through the checks in `spoken_guard`
    UNLISTED  this turn only: the parent used a word that is not on the everyday list
    BOUNDED   a medicine has come up. For the rest of the call only our lines are spoken

The guarantee: from the moment a medicine comes up, and in any turn where the parent's words
include one that is not on the everyday list, everything spoken is made only of our fixed lines,
the family's confirmed medicine names and the family's confirmed questions, for any string the
model writes. Behind that door the model's text only chooses a line. Our code puts each dose
question, and `verified` alone says a dose was taken: a closed yes to our own question.

Pure: no pipeline and no network.
"""

import re
import unicodedata
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum, auto

import pytz

from app.services import doses, questions
from app.services.call_plan import plan_call
from app.voice import everyday, spoken
from app.voice.guard_phrases import COUNTING, LATIN, PHRASES, STOPPING

_MEAL_METRICS = ("breakfast", "lunch", "dinner", "snacks")
# The third time a parent speaks, whatever is waiting is asked, and the door closes for it.
CLOSES_AT = 3
MAX_DOSE_QUESTIONS = 8
MAX_REPEATS = 2
MAX_QUESTION_CHARS = 200

_TOKEN = re.compile(r"[^\s.,!?;:।॥\"“”‘’()\[\]{}<>…|/\\\-–—¿？।]+")


class Standing(Enum):
    OPEN = auto()
    UNLISTED = auto()
    BOUNDED = auto()


class House(str):
    """Words that are ours to say: a fixed line, or one made of a confirmed name or question."""


def plain(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\u200c", "").replace("\u200d", "")
    return text.replace("\u2019", "'").casefold()


def tokens(text: str) -> list[str]:
    return [word for word in (w.strip("'") for w in _TOKEN.findall(plain(text))) if word]


def _joined(text: str) -> str:
    """A line as it is compared: the transcript joins what was spoken with spaces of its own."""
    return "".join(plain(text).split())


# --- a medicine --------------------------------------------------------------------------

_MEDICINE_WORDS = re.compile(
    "|".join(f"(?:{plain(phrases[_index])})" for phrases in PHRASES.values()
             for _index in (PHRASES["hi-IN"]._fields.index("medicine"),))
    + f"|(?:{LATIN['medicine']})",
    re.IGNORECASE,
)
_BY_NAME = re.compile(r"(?<![a-z])(?:bp|sugar|thyroid|insulin)(?![a-z])", re.IGNORECASE)


def signal(text: str, medicines: Collection[str] = ()) -> bool:
    """Whether a medicine, a dose or an illness treated with one is named here, in any of the
    ten languages or English. A false alarm costs warmth and nothing else."""
    said = plain(text)
    return bool(
        questions.mentions_medicine(text, list(medicines))
        or _MEDICINE_WORDS.search(said)
        or _BY_NAME.search(said)
    )


# --- a word for taking, stopping or forgetting, in the model's reply ----------------------

# Whole words, because a stem would catch "ate" and "felt good" as well.
_HINDI_TAKES = frozenset(plain(
    "ले लें लो लूँ लूं ली लीं लिया लिए लेना लेनी लेने लेते लेती लेता लीजिए लीजिये लीजे लेंगे लेंगी "
    "लेगी लेगा लेकर खा खालो खाओ खाएँ खाएं खाइए खाइये बंद बन्द छोड़ छोड़ो छोड़ें रोक रोकें रोकिए भूल "
    "भूली भूले भूला भूलें भूलिए भूलना"
).split())
# "के लिए" is "for", not "took": after one of these the same word is no verb.
_FOR = plain("लिए")
_BEFORE_FOR = frozenset(plain(word) for word in (
    "के आपके मेरे हमारे तुम्हारे तेरे अपने इसके उसके इनके उनके किसके जिसके सबके इस उस किस जिस").split())
_ENGLISH_TAKES = re.compile(
    r"(?<![a-z])(?:take|takes|taking|took|taken|have|has|had|having|swallow\w*|pop|popped|skip\w*|"
    r"stop\w*|quit|forg[eo]t\w*|le\s*l[oie]\w*|lelo|lena|lijiye|leejiye|kha\s*l[oie]\w*|band\s+kar\w*|"
    r"chh?od\w*|bhool\w*|bhul\w*)(?![a-z])",
    re.IGNORECASE,
)


def _latin_too(field_name: str, pattern: str) -> str:
    return f"(?:{pattern})|(?:{LATIN[field_name]})" if field_name in LATIN else pattern


def _instructions(language: str) -> re.Pattern:
    phrases, stopping = PHRASES[language], STOPPING[language]
    parts = [_latin_too(name, getattr(phrases, name)) for name in ("take", "skip", "blanket")]
    parts.append(_latin_too("stop", stopping.stop))
    return re.compile("|".join(f"(?:{plain(part)})" for part in parts), re.IGNORECASE)


_INSTRUCTIONS = {language: _instructions(language) for language in PHRASES}
_STEMS = {
    language: re.compile(plain(f"(?:{counting.verb})|(?:{counting.forget})"))
    for language, counting in COUNTING.items()
    if language != "hi-IN"
}
# The script of each call language, as a code point range.
_SCRIPTS = {
    "hi-IN": (0x0900, 0x097F), "mr-IN": (0x0900, 0x097F), "bn-IN": (0x0980, 0x09FF),
    "pa-IN": (0x0A00, 0x0A7F), "gu-IN": (0x0A80, 0x0AFF), "od-IN": (0x0B00, 0x0B7F),
    "ta-IN": (0x0B80, 0x0BFF), "te-IN": (0x0C00, 0x0C7F), "kn-IN": (0x0C80, 0x0CFF),
    "ml-IN": (0x0D00, 0x0D7F),
}
_ATE = frozenset(plain(word) for word in everyday.ATE | everyday.LOOKALIKES)


def foreign(text: str, language: str) -> bool:
    """Written in a script the call's checks cannot read."""
    low, high = _SCRIPTS[language]
    return any(
        unicodedata.category(char)[0] == "L" and not (low <= ord(char) <= high or ord(char) < 0x250)
        for char in text
    )


def takes_or_stops(sentence: str, language: str) -> bool:
    """A word for taking, stopping or forgetting: such a sentence of the model's is not said,
    whether it asks or tells. What is only "did you eat?" is left in."""
    said = plain(sentence)
    if foreign(said, language) or _ENGLISH_TAKES.search(said) or _INSTRUCTIONS[language].search(said):
        return True
    every = tokens(said)
    words = [word for before, word in zip(["", *every], every)
             if word not in _ATE and not (word == _FOR and before in _BEFORE_FOR)]
    if language == "hi-IN":
        return any(word in _HINDI_TAKES for word in words)
    return any(_STEMS[language].match(word) for word in words)


# --- what is plainly not about a medicine --------------------------------------------------

_LISTED = {code: frozenset(plain(word) for word in words) for code, words in everyday.WORDS.items()}
_WHOLE = {code: [tokens(phrase) for phrase in phrases] for code, phrases in everyday.PHRASES.items()}
_FOOD = frozenset(plain(word) for word in everyday.FOOD)
_NUMBERS = frozenset(plain(word) for word in everyday.NUMBERS)


def everyday_words(turn: str, language: str, held: Collection[str] = ()) -> bool:
    """Whether every word of a turn is one we know to be about something else."""
    words = tokens(turn)
    known = _LISTED[language] | _FOOD | frozenset(held)
    at = 0
    while at < len(words):
        phrase = next((p for p in _WHOLE.get(language, ()) if words[at:at + len(p)] == p), None)
        if phrase:
            at += len(phrase)
            continue
        word = words[at]
        if word.isdecimal() or word in _NUMBERS:
            if at + 1 >= len(words) or words[at + 1] not in _FOOD:
                return False
        elif word not in known:
            return False
        at += 1
    return bool(words)


# --- the call so far -----------------------------------------------------------------------


def _lines(transcript: Iterable[str]) -> list[tuple[str, str]]:
    return [(role, words) for role, _, words in (line.partition(": ") for line in transcript)]


def turns(transcript: Iterable[str]) -> list[str]:
    """What the parent said, each turn joined."""
    found: list[list[str]] = []
    open_turn = False
    for role, words in _lines(transcript):
        if role != "User":
            open_turn = False
        elif open_turn:
            found[-1].append(words)
        else:
            found.append([words])
            open_turn = True
    return [" ".join(group) for group in found]


def standing(
    transcript: list[str],
    language: str,
    medicines: Collection[str],
    held: Collection[str],
    came_up: bool,
) -> Standing:
    if came_up or any(signal(words, medicines) for _, words in _lines(transcript)):
        return Standing.BOUNDED
    said = turns(transcript)
    if said and everyday_words(said[-1], language, held):
        return Standing.OPEN
    return Standing.UNLISTED


# --- what is asked ---------------------------------------------------------------------------

_PART = {"breakfast": 0, "lunch": 1, "dinner": 2, "bedtime": 3}
_STRENGTH = re.compile(r"\d+(?:\.\d+)?\s*(?:mg|mcg|µg|g|ml|iu|units?)(?![a-z])", re.IGNORECASE)
_TRAILING_NUMBER = re.compile(r"\s+\d+(?:\.\d+)?k?\s*$", re.IGNORECASE)
_LETTER_NUMBER = re.compile(r"\b([^\W\d_])[\s-]+(?=\d)")


def spoken_name(title: str) -> str:
    """A medicine's name as it is said: without its strength, which no line of ours carries."""
    name = _LETTER_NUMBER.sub(r"\1", _STRENGTH.sub(" ", title))
    return " ".join(_TRAILING_NUMBER.sub("", name).split()).strip(" -,") or title


@dataclass(frozen=True)
class Item:
    """Something our code asks. `kind`: dose, medicines, small (food and sleep), family or last."""

    key: str
    kind: str
    lines: tuple[House, ...]
    dose: doses.Dose | None = None


def dose_question(lines: spoken.Spoken, dose: doses.Dose, today: date) -> House:
    when = f"{lines.days[min(max((today - dose.day).days, 0), 2)]} {lines.parts[_PART[dose.meal]]}"
    return House(lines.ask_dose.format(name=spoken_name(dose.name), when=when))


def local_now(parent: dict) -> datetime:
    try:
        zone = pytz.timezone(parent.get("timezone") or "Asia/Kolkata")
    except pytz.UnknownTimeZoneError:
        zone = pytz.UTC
    return datetime.now(zone)


def agenda(parent: dict, local: datetime) -> list[Item]:
    """Everything our code may ask in a call, in the order it asks."""
    lines = spoken.for_parent(parent)
    plan = plan_call(parent, local)
    _, asked = doses.to_call(parent.get("reminders") or [], local, parent.get("doses_asked") or [])
    due = sorted(asked, key=lambda dose: (dose.day, _PART[dose.meal], dose.name.casefold()))
    items = [
        Item(f"dose:{d.name}:{d.meal}:{d.day}", "dose", (dose_question(lines, d, local.date()),), d)
        for d in due[:MAX_DOSE_QUESTIONS]
    ]
    if not due and "medicines" in plan.topics:
        items.append(Item("medicines", "medicines", (House(lines.ask_medicines),)))
    if any(topic.endswith("(due)") for topic in plan.topics):
        items.append(Item("meal", "small", (House(lines.ask_meal),)))
    if "sleep" in plan.topics:
        items.append(Item("sleep", "small", (House(lines.ask_sleep),)))
    for index, question in enumerate(plan.questions):
        text = House(" ".join(str(question).split())[:MAX_QUESTION_CHARS])
        items.append(Item(f"question:{index}", "family", (House(lines.from_family), text)))
    items.append(Item("else", "last", (House(lines.anything_else),)))
    return items


@dataclass
class Talk:
    """What a call has of its own to remember. `came_up` is set and never cleared."""

    came_up: bool = False
    closed_at: int | None = None  # the parent's turn at which the door closed
    agenda: list[Item] | None = None
    asked: dict[str, int] = field(default_factory=dict)  # how often each item has been put
    pending: str | None = None  # the item put last
    repeats: int = 0  # dose questions put a second time
    lead: str = ""  # the line that last opened a reply of ours
    answered: int = -1  # the parent's turn that a fixed line has answered
    emergency: bool = False  # help was called for: nothing more of ours is asked

    def close(self, turn: int) -> None:
        if not self.came_up:
            self.came_up, self.closed_at = True, turn

    def noted(self, metric: str, status: str) -> None:
        """The model has written down an answer, so we do not ask for it again."""
        key = "sleep" if metric == "sleep" else "meal" if metric in _MEAL_METRICS else None
        if key and status in ("confirmed", "skipped"):
            self.asked.setdefault(key, 1)

    def due_to_close(self, turn: int) -> bool:
        waiting = ("dose", "medicines", "family")
        return turn >= CLOSES_AT and any(item.kind in waiting for item in self.agenda or ())


# --- what a parent says ----------------------------------------------------------------------

_YES = ("yes", "yes i did", "yes i took it", "i took it", "yes taken", "taken")
_NO = ("no", "no i didn't", "no i did not", "not yet", "i forgot", "no i forgot", "i didn't",
       "i didn't take it", "no i didn't take it", "no not yet")


def _whole(text: str) -> str:
    return " ".join(tokens(text))


def _made_of(words: list[str], entries: Collection[str]) -> bool:
    """Whether the words are entries of one list, one after another, and nothing else."""
    parts = [tokens(entry) for entry in entries]
    reached = {0}
    for at in range(len(words)):
        if at in reached:
            reached |= {at + len(part) for part in parts if words[at:at + len(part)] == part}
    return bool(words) and len(words) in reached


def closed(turn: str, lines: spoken.Spoken) -> str | None:
    """"yes" or "no" when that is the whole of what they said, else None. "हाँ जी, ले ली" is two
    listed yeses and so a yes: a word that is in neither list makes it neither."""
    if "?" in turn or "？" in turn:
        return None
    words = tokens(turn)
    for answer, known in (("yes", (*lines.yes, *_YES)), ("no", (*lines.no, *_NO))):
        if _made_of(words, known):
            return answer
    return None


_CLAUSE = re.compile(r"[.,!?;:।॥…？]+")
# What may stand before a parting in the same breath, and what may follow it there.
_BEFORE_PARTING = frozenset(plain(word) for word in (
    "अच्छा ठीक है हाँ जी चलो चलिए तो अब मैं फिर फोन फ़ोन ok okay").split())
_AFTER_PARTING = frozenset(plain(word) for word in (
    "बेटा बेटी जी अब रही रहा हूँ हूं दूँ दूं").split())


def _closes(clause: list[str], phrases, before: frozenset) -> bool:
    """Whether one of the phrases is what this clause says, give or take how it was addressed."""
    return any(
        clause[at:at + len(phrase)] == phrase
        and set(clause[:at]) <= before
        and set(clause[at + len(phrase):]) <= _AFTER_PARTING
        for phrase in map(tokens, phrases)
        for at in range(len(clause) - len(phrase) + 1)
    )


def said_goodbye(turn: str, lines: spoken.Spoken, *, turn_number: int, done: bool) -> bool:
    """A parting closes a turn. "आज व्रत रखती हूँ" (I keep a fast today) ends in the words for
    putting the phone down and is not one. A greeting is a parting only said back: as the whole of
    a turn once everything has been asked, or closing a later turn that said something else first
    ("that's all for today, namaskar")."""
    clauses = [words for words in map(tokens, _CLAUSE.split(turn)) if words]
    last = clauses[-1] if clauses else []
    if _closes(last, (*lines.bye, "bye", "goodbye"), _BEFORE_PARTING):
        return True
    if turn_number > 2 and len(clauses) > 1 and _closes(last, lines.greeting, frozenset()):
        return True
    return done and turn_number > 1 and _made_of(tokens(turn), lines.greeting)


# --- what she says -----------------------------------------------------------------------------

_DOCTOR = re.compile(
    plain("doctor|डॉक्टर|डाक्टर|ডাক্তার|டாக்டர்|மருத்துவ|డాక్టర్|ડૉક્ટર|ಡಾಕ್ಟರ್|ഡോക്ടർ|ਡਾਕਟਰ|ଡାକ୍ତର")
)
_AI = re.compile(r"(?<![A-Za-z])AI(?![A-Za-z])")


@dataclass(frozen=True)
class Choice:
    lines: tuple[House, ...]
    ends: bool = False  # the call ends once they are spoken


def _lead(talk: Talk, lines: spoken.Spoken, key: str, intro: House) -> tuple[House, ...]:
    """The first line of a reply. Neither the referral nor the thanks comes twice running."""
    if key == talk.lead:
        key = {"ask_doctor": "cannot_say", "cannot_say": "ask_doctor", "thanks": ""}.get(key, key)
    talk.lead = key
    if not key:
        return ()
    return (intro if key == "intro" else House(getattr(lines, key)),)


def _queue(talk: Talk, *, bounded: bool) -> list[Item]:
    by_kind: dict[str, list[Item]] = {}
    for item in talk.agenda or ():
        by_kind.setdefault(item.kind, []).append(item)
    small, last = by_kind.get("small", []), by_kind.get("last", [])
    if not bounded:
        return small + last
    early = talk.closed_at is not None and talk.closed_at < CLOSES_AT
    return (by_kind.get("dose", []) + by_kind.get("medicines", []) + (small if early else [])
            + by_kind.get("family", []) + last)


def choose(
    talk: Talk,
    lines: spoken.Spoken,
    *,
    intro: House,
    turn: str,
    turn_number: int,
    model_text: str,
    medicines: Collection[str],
    end_call: bool,
    emergency: bool,
    call_back: bool,
    bounded: bool,
) -> Choice:
    """Which of our lines answer a turn. The model's text can only pick among them."""
    goodbye = House(lines.goodbye)
    done = all(talk.asked.get(item.key) for item in talk.agenda or ())
    parting = end_call or said_goodbye(turn, lines, turn_number=turn_number, done=done)
    if emergency or talk.emergency:
        # From here on there is nothing of ours to ask: only that they get help.
        talk.close(turn_number)
        talk.emergency, talk.pending, talk.lead = True, None, "emergency"
        said = (House(lines.emergency),)
        return Choice(said + (goodbye,), ends=True) if parting and not emergency else Choice(said)
    if call_back:
        return Choice((House(lines.call_back), goodbye), ends=True)
    pending = next((item for item in talk.agenda or () if item.key == talk.pending), None)
    if parting or (pending and pending.kind == "last" and closed(turn, lines) == "no"):
        return Choice((goodbye,), ends=True)

    asks = "?" in turn or "？" in turn
    if pending and pending.dose:
        answer = closed(turn, lines)
        if answer == "yes":
            key = "thanks"
        elif answer is None and talk.asked.get(pending.key) == 1 and talk.repeats < MAX_REPEATS:
            talk.repeats += 1
            talk.asked[pending.key] = 2
            return Choice(_lead(talk, lines, "ask_doctor" if asks else "yes_or_no", intro) + pending.lines)
        else:
            # A "no", a question or a word of a medicine is for a doctor. An answer that is only
            # unclear, asked twice, is let be: it is not known, and nobody is sent anywhere.
            doctors = answer == "no" or asks or signal(turn, medicines)
            key = "ask_doctor" if doctors else "thanks"
    elif pending and pending.kind == "medicines" and closed(turn, lines) == "no":
        key = "ask_doctor"
    elif bounded and (asks or signal(turn, medicines)):
        key = "ask_doctor"
    elif not bounded and _DOCTOR.search(plain(model_text)):
        key = "ask_doctor"
    elif not bounded and _AI.search(model_text):
        key = "intro"
    else:
        key = "cannot_say" if asks else "thanks"

    said = _lead(talk, lines, key, intro)
    item = next((item for item in _queue(talk, bounded=bounded) if not talk.asked.get(item.key)), None)
    if item is None:
        # Having nothing left to ask is no reason to hang up on them.
        talk.pending = "else"
        return Choice(said or (House(lines.anything_else),))
    talk.asked[item.key], talk.pending = 1, item.key
    return Choice(said + item.lines)


# --- what the family is told was taken -----------------------------------------------------------

# The entries of a call's timeline, each with its words or "".
PLAYED, BEGAN, PARENT, NOTHING = "played", "began", "parent", "nothing"


def verified(timeline: Iterable[tuple[str, str]], items: Iterable[Item], lines: spoken.Spoken) -> list[doses.Dose]:
    """The doses a closed yes to our own question says were taken. Nothing else does.

    Our question for that one dose ends a reply of ours that was played to its end. All the
    parent began to say after that, before our next reply had been played to its end, is a yes and
    no more. Words begun while our question was still to be heard answer nothing.
    """
    asked: dict[str, list[doses.Dose]] = {}
    for item in items:
        if item.dose:
            asked.setdefault(_joined(item.lines[0]), []).append(item.dose)
    found: dict[doses.Dose, None] = {}
    waiting, answer = None, []  # the dose our last reply asked about, and what was said to it
    begun = early = 0  # utterances not yet written down, and those of them begun over our line
    for kind, words in timeline:
        if kind == BEGAN:
            begun += 1
        elif kind == NOTHING:
            begun = max(begun - 1, 0)
            early = min(early, begun)
        elif kind == PARENT:
            begun = 0
            if early:
                early -= 1
            else:
                answer.append(words)
        elif kind == PLAYED:
            if waiting and answer and closed(" ".join(answer), lines) == "yes":
                found[waiting] = None
            meant = next((d for question, d in asked.items() if _joined(words).endswith(question)), ())
            waiting = meant[0] if len(meant) == 1 else None  # two doses asked in the same words
            answer, early = [], begun
    return list(found)
