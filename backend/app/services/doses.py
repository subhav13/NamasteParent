"""A dose is a medicine, a meal and a day, and everything about medicines is kept that way.

Which doses a call has to ask about, which have been answered, and what the answers add up to
are all decided here. The prompt, the scores, the merging of two calls and the family's card
read the result, so they cannot disagree.

An answer is a dict as a note stores it: name, dose (the meal), answer and, given here by code
from the meal and the time of the call, the day. `NO_ANSWER` marks a dose a call had to ask
about and did not hear of, and `DUE_LATER` what was said of a dose whose time had not come.

A dose a call leaves open is asked about once more, on the next day, and then left alone.
"""

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from app.schemas import HealthReport
from app.services.dose_times import POSSIBLE_FROM, SLOTS
from app.services.reminders import running
from app.utils.scheduling import DAY_STARTS_HOUR, parse_iso, to_local

# A call asks about every dose that came due since the same time yesterday, and one time more
# about a dose that the call of the day before left open.
LOOK_BACK = timedelta(hours=24)
CARRY = 2 * LOOK_BACK
MAX_MEDICINES = 8  # more would turn a chat into a checklist
ANY_MEAL = "not said"
NOT_VERIFIED = "not verified"
NO_ANSWER = "no answer"
DUE_LATER = "due later"
LATER = "will take it later"
# What says nothing yet of what happened. A real answer outweighs both, and "no answer" the other.
_RANK = {DUE_LATER: 0, NO_ANSWER: 1, NOT_VERIFIED: 2}
# An answer that closes the matter. "Will take it later" does not: the next call asks again.
SETTLED = frozenset({NOT_VERIFIED, "took it", "forgot it", "refused it"})
# The parent did not take it and is not about to: forgetting is as much a miss as refusing.
_MISSED = frozenset({"forgot it", "refused it"})
_NOT_YET = frozenset({"forgot it", LATER})
# What can be known of medicines without knowing which dose: bad news is kept, "taken" is not.
_BAD_NEWS = ("missed", "partial", "pending")
_MEAL_ORDER = ("breakfast", "lunch", "dinner", "bedtime")
_TODAY = {
    "breakfast": "this morning",
    "lunch": "this afternoon",
    "dinner": "this evening",
    "bedtime": "tonight",
}
_YESTERDAY = {
    "breakfast": "yesterday",
    "lunch": "yesterday",
    "dinner": "last night",
    "bedtime": "last night",
}
_EARLIER = {
    "breakfast": "the day before yesterday",
    "lunch": "the day before yesterday",
    "dinner": "the night before last",
    "bedtime": "the night before last",
}
_STRENGTH = re.compile(r"\d+(?:\.\d+)?\s*(?:mg|mcg|µg|g|ml|iu|units?)\b")
_FORMS = re.compile(r"\b(?:tablets?|tabs?|capsules?|caps?|syrups?|syp)\b\.?")
# "B-12" and "B 12" are B12: a number after a lone letter is part of the name.
_LETTER_NUMBER = re.compile(r"\b([^\W\d_])[\s-]+(?=\d)")
_NUMBER = re.compile(r"\d+k?")  # a strength written without its unit: 40, 500, 60k
# Words that name no medicine in particular: "the BP tablet", "sugar ki goli".
_GENERAL = frozenset(
    "bp blood pressure sugar diabetes diabetic heart thyroid cholesterol medicine medicines "
    "medication pill pills goli dawai dava the my her his a of for ki ka wali morning night "
    "evening".split()
)


@dataclass(frozen=True)
class Dose:
    name: str
    meal: str  # breakfast, lunch, dinner or bedtime
    day: date

    def answer(self, said: str) -> dict:
        return {"name": self.name, "dose": self.meal, "answer": said, "day": self.day.isoformat()}


# The confirmed doses a call is about, each with the times of day it was due at.
Due = dict[Dose, list[str]]


def _meal(slot: str) -> str:
    return slot.rpartition("_")[2]


def _care_day(local: datetime) -> date:
    """The day a call counts towards: before it starts again, a call closes the day before."""
    return (local.replace(tzinfo=None) - timedelta(hours=DAY_STARTS_HOUR)).date()


def due(reminders: list[dict], local: datetime, back: timedelta = LOOK_BACK) -> Due:
    """Every confirmed dose whose time came in the last `back`, on the parent's clock."""
    now = local.replace(tzinfo=None)  # wall clock times: a dose is due by the clock on the wall
    found: dict[tuple, tuple[Dose, list[str]]] = {}
    for reminder in reminders:
        if reminder["kind"] != "medicine":
            continue
        for day in (now.date() - timedelta(days=n) for n in range(back.days, -1, -1)):
            for slot, (hour, minute) in SLOTS.items():
                at = datetime.combine(day, time(hour, minute))
                if slot in reminder["slots"] and running(reminder, day) and now - back < at <= now:
                    # The same medicine on two prescriptions is one dose.
                    dose = Dose(reminder["title"], _meal(slot), day)
                    key = (dose.name.casefold(), dose.meal, day)
                    _, slots = found.setdefault(key, (dose, []))
                    if slot not in slots:
                        slots.append(slot)
    return dict(found.values())


def _same_dose(one: dict, other: dict) -> bool:
    """Where either did not say which meal or day it meant, it is taken to be the same."""
    meals = (one["dose"], other["dose"])
    days = (one.get("day"), other.get("day"))
    return (
        one["name"].casefold() == other["name"].casefold()
        and (meals[0] == meals[1] or ANY_MEAL in meals)
        and (days[0] == days[1] or not all(days))
    )


def _answer_to(dose: Dose, answers: list[dict]) -> str | None:
    """What has settled this dose, if anything has.

    An answer still without a meal fitted no dose that had come round when it was given, so it
    settles none that comes round later.
    """
    asked = dose.answer(NO_ANSWER)
    given = [
        a["answer"]
        for a in answers
        if a["answer"] in SETTLED and a["dose"] == dose.meal and _same_dose(a, asked)
    ]
    return given[-1] if given else None


def _times_asked(dose: Dose, answers: list[dict], before: date) -> int:
    """On how many days before this one an earlier call asked about a dose."""
    asked = dose.answer(NO_ANSWER)
    return len(
        {
            day
            for a in answers
            if a["dose"] == dose.meal and _same_dose(a, asked)
            for day in a.get("asked_on") or []
            if day < before.isoformat()
        }
    )


def to_call(reminders: list[dict], local: datetime, answers: list[dict]) -> tuple[Due, Due]:
    """The doses a call is about, and those of them it has to ask about.

    It is about the doses of the last day, and any that the day before's call asked about and
    left open. None is asked about on a third day: a dose of the last day can have been asked
    about on one day before this one at most, and an older one is carried only after just one.
    """
    today = _care_day(local)
    window = due(reminders, local)
    carried = {
        dose: slots
        for dose, slots in due(reminders, local, CARRY).items()
        if dose not in window
        and _times_asked(dose, answers, today) == 1
        and not _answer_to(dose, answers)
    }
    found = carried | window
    return found, {dose: slots for dose, slots in found.items() if not _answer_to(dose, answers)}


def _when(slot: str, day: date, today: date) -> str:
    relation, _, meal = slot.rpartition("_")
    named = (_TODAY, _YESTERDAY, _EARLIER)[min(max((today - day).days, 0), 2)][meal]
    return f"{named} {relation} {meal}" if relation else f"{named} at bedtime"


def _by_medicine(doses: Due, today: date) -> list[tuple[str, list[str]]]:
    named: dict[str, tuple[str, list[str]]] = {}
    for dose, slots in doses.items():
        _, times = named.setdefault(dose.name.casefold(), (dose.name, []))
        times += [_when(slot, dose.day, today) for slot in slots]
    return list(named.values())


def to_ask(doses: Due, today: date) -> list[str]:
    """Such as "Metformin (last night after dinner)". The strength is never part of it."""
    return [f"{name} ({', '.join(times)})" for name, times in _by_medicine(doses, today)][
        :MAX_MEDICINES
    ]


def already_answered(doses: Due, answers: list[dict], today: date) -> list[str]:
    """Such as "Metformin (this morning after breakfast): took it"."""
    return [
        f"{dose.name} ({', '.join(_when(slot, dose.day, today) for slot in slots)}): {said}"
        for dose, slots in doses.items()
        if (said := _answer_to(dose, answers))
    ]


# --- the name a model wrote, and the name on the paper --------------------------


def _words(name: str) -> list[str]:
    """What is left of a name without its strength and its form."""
    text = _FORMS.sub(" ", _STRENGTH.sub(" ", name.casefold()))
    return re.findall(r"[^\W_]+", _LETTER_NUMBER.sub(r"\1", text))


def naming_words(name: str) -> list[str]:
    """The words of a name that can only mean that medicine: not "BP", "tablet" or its strength."""
    return [w for w in _words(name) if len(w) >= 3 and w not in _GENERAL and not _NUMBER.fullmatch(w)]


def _one_slip(one: str, other: str) -> bool:
    """One letter put wrong, left out or added."""
    if abs(len(one) - len(other)) > 1:
        return False
    short, long = sorted((one, other), key=len)
    at = next((i for i, letter in enumerate(short) if letter != long[i]), len(short))
    return short[at + (len(short) == len(long)) :] == long[at + 1 :]


def _same_words(one: list[str], other: list[str]) -> bool:
    return "".join(one) == "".join(other)


def _number_left_out(one: list[str], other: list[str]) -> bool:
    """The same name, with a number on one side only: "Telma" for "Telma 40"."""
    numbers = [[word for word in words if _NUMBER.fullmatch(word)] for words in (one, other)]
    rest = [[word for word in words if not _NUMBER.fullmatch(word)] for words in (one, other)]
    return bool(rest[0]) and rest[0] == rest[1] and not all(numbers)


def _close(one: list[str], other: list[str]) -> bool:
    """One slip of spelling apart, as a model makes: "Medformin" for "Metformin"."""
    joined, others = "".join(one), "".join(other)
    # A number or a single letter is what tells two medicines apart: B6 and B12, vitamin B and D.
    marks = [
        [word for word in words if len(word) <= 2 or any(c.isdigit() for c in word)]
        for words in (one, other)
    ]
    return marks[0] == marks[1] and min(len(joined), len(others)) >= 5 and _one_slip(joined, others)


# The ways two written names can be one medicine, the surest first.
_SUREST_FIRST = (_same_words, _number_left_out, _close)


def likeness(one: str, other: str) -> int | None:
    """How surely two written names mean one medicine: 0 is the surest, None is not at all."""
    mine, theirs = _words(one), _words(other)
    if not mine or not theirs:
        return None
    return next((tier for tier, alike in enumerate(_SUREST_FIRST) if alike(mine, theirs)), None)


def spelling(name: str) -> str:
    """A name as it is spelled, without its form, its strength or a bare number."""
    return "".join(word for word in _words(name) if not _NUMBER.fullmatch(word))


def numbers_in_name(name: str) -> list[str]:
    """The strength a name carries, as in "Telma 40" or "Dolo 650". Not the 12 of "B12"."""
    return [*_STRENGTH.findall(name.casefold()), *(w for w in _words(name) if _NUMBER.fullmatch(w))]


def confirmed_name(said: str, names: list[str]) -> str:
    """The confirmed medicine meant by `said`, when exactly one is. Else the name as it was said."""
    known = {name.casefold(): name for name in names}
    if said.casefold() in known:
        return known[said.casefold()]
    mine = _words(said)
    if not mine:
        return said
    for alike in _SUREST_FIRST:
        if found := [name for name in known.values() if alike(mine, _words(name))]:
            return found[0] if len(found) == 1 else said
    return said


def _is_general(name: str, names: list[str]) -> bool:
    """Such as "BP tablet" or "the tablet": it says that there is a medicine, not which."""
    return name.casefold() not in {n.casefold() for n in names} and set(_words(name)) <= _GENERAL


# --- answers ---------------------------------------------------------------------


def _times(reminders: list[dict], name: str, meal: str, day: date) -> list[datetime]:
    """When a confirmed medicine is due at a meal on a day."""
    return [
        datetime.combine(day, time(*SLOTS[slot]))
        for reminder in reminders
        if reminder["kind"] == "medicine"
        and reminder["title"].casefold() == name.casefold()
        and running(reminder, day)
        for slot in reminder["slots"]
        if _meal(slot) == meal
    ]


def _fitting(asked: Iterable[Dose], name: str, meal: str) -> list[Dose]:
    """The doses asked about that an answer can be about, the newest first."""
    fits = [
        dose
        for dose in asked
        if dose.name.casefold() == name.casefold() and meal in (ANY_MEAL, dose.meal)
    ]
    return sorted(fits, key=lambda dose: (dose.day, _MEAL_ORDER.index(dose.meal)), reverse=True)


def dated(
    answer: dict, called_at: datetime, asked: Iterable[Dose], reminders: list[dict]
) -> dict | None:
    """An answer with its day, and the confirmed name of its medicine where one is meant.

    It is about the newest dose the call asked about that fits. A dose nobody asked about is the
    latest one that can have been taken: last night's, if dinner cannot have been eaten yet.

    "I will take it later" cannot be said of a day gone by: it is about the next dose, and the
    one asked about stays open. None is left where the course has no next dose.
    """
    if answer.get("day"):
        return answer
    names = [r["title"] for r in reminders if r["kind"] == "medicine"]
    name, meal, said = confirmed_name(answer["name"], names), answer["dose"], answer["answer"]
    now = called_at.replace(tzinfo=None)
    today = _care_day(now)
    if fits := _fitting(asked, name, meal):
        meal, day = fits[0].meal, fits[0].day
    elif meal == ANY_MEAL:
        day = today
    else:
        day = now.date() - timedelta(days=now.time() < POSSIBLE_FROM[meal])
    if said == LATER:
        if day < today:
            ahead = (now.date(), now.date() + timedelta(days=1))
            if any(_times(reminders, name, meal, on) for on in (day, *ahead)):
                day = next(
                    (on for on in ahead if any(at > now for at in _times(reminders, name, meal, on))),
                    None,
                )
                if day is None:
                    return None
            else:  # nothing confirmed to say when the next is
                day = today
        times = _times(reminders, name, meal, day)
        if times and min(times) > now:
            said = DUE_LATER
    return {**answer, "name": name, "dose": meal, "answer": said, "day": day.isoformat()}


@dataclass
class _Reading:
    """Only a complete sequence identifies the days of repeated questions."""

    positions: dict[Dose, str] = field(default_factory=dict)
    unresolved: bool = False


def _dated_together(
    answers: list[dict], called_at: datetime, asked: Due, reminders: list[dict],
    *, reading: _Reading | None = None,
) -> list[dict]:
    """One call's answers, dated.

    A name that says only "the tablet" is the one medicine left to hear of, where there is just one.
    Answers that name their meal go first, so that one that does not cannot take their dose from
    them, and hide that it was forgotten. Where two doses of one meal were asked about and there
    are two answers, each has one, the older first, as they were asked.
    """
    names = [r["title"] for r in reminders if r["kind"] == "medicine"]
    named = [{**a, "name": confirmed_name(a["name"], names)} for a in answers]
    grouped: dict[tuple[str, str], list[dict]] = {}
    for answer in named:
        if _is_general(answer["name"], names):
            meant = {
                dose.name.casefold(): dose.name
                for dose in asked
                if answer["dose"] in (ANY_MEAL, dose.meal)
                and not any(_fitting([dose], a["name"], a["dose"]) for a in named)
            }
            if len(meant) == 1:
                answer = answer | {"name": next(iter(meant.values()))}
        grouped.setdefault((answer["name"].casefold(), answer["dose"]), []).append(answer)

    found: dict[tuple, dict] = {}
    for (name, meal), given in sorted(grouped.items(), key=lambda group: group[0][1] == ANY_MEAL):
        free = [
            dose
            for dose in asked
            if meal != ANY_MEAL
            or not any(_same_dose(one, dose.answer(NO_ANSWER)) for one in found.values())
        ]
        fits = _fitting(free, name, meal)
        # Historical imports retain their original dating rules. A live reader
        # supplies no day, so a partial sequence cannot be aligned to either end.
        if reading is not None and len({d.day for d in fits}) > 1:
            if len(given) != len(fits):
                reading.unresolved |= any(a["answer"] != NO_ANSWER for a in given)
                continue
            reading.positions.update((d, a["answer"]) for d, a in zip(fits, reversed(given)))
        # Else two answers about one dose are one: the last counts.
        last = next((a for a in reversed(given) if a["answer"] != NO_ANSWER), given[-1])
        pairs = zip(reversed(given), fits) if min(len(given), len(fits)) > 1 else [(last, None)]
        for answer, dose in pairs:
            one = dated(answer, called_at, [dose] if dose else free, reminders)
            if one is None:
                continue
            key = (one["name"].casefold(), one["dose"], one["day"])
            if key not in found or one["answer"] != DUE_LATER:
                found[key] = one
    return list(found.values())


def with_days(
    answers: list[dict], created_at: str | datetime, reminders: list[dict], timezone: str | None
) -> list[dict]:
    """A saved call's answers with their days: a call saved without them gets them here."""
    at = to_local(parse_iso(created_at), timezone)
    undated = [answer for answer in answers if not answer.get("day")]
    return [a for a in answers if a.get("day")] + _dated_together(
        undated, at, due(reminders, at), reminders
    )


def newer_wins(older: list[dict], newer: list[dict]) -> list[dict]:
    """Two calls' answers as one. A newer answer replaces an older one about the same dose.

    Hearing nothing of a dose replaces nothing that was heard of it.
    """

    def rank(answer: dict) -> int:
        return _RANK.get(answer["answer"], 3)

    kept = [
        old
        for old in older
        if not any(
            _same_dose(old, new) and (rank(new) == 3 or rank(new) > rank(old)) for new in newer
        )
    ]
    heard = [new for new in newer if rank(new) == 3]
    silent = [
        new for new in newer if rank(new) < 3 and not any(_same_dose(old, new) for old in kept)
    ]
    return kept + heard + silent


def answers_of(report: dict) -> list[dict]:
    """A saved report's answers, with one for each medicine it only lists as taken or pending."""
    given = list(report.get("medicine_answers") or [])
    named = {answer["name"].casefold() for answer in given}
    for field, answer in (("medicines_taken", "took it"), ("medicines_pending", "will take it later")):
        given += [
            {"name": name, "dose": ANY_MEAL, "answer": answer}
            for name in report.get(field) or []
            if name.casefold() not in named
        ]
    return given


def unexplained(report: dict) -> str | None:
    """Bad news in a report that says of no dose what happened to it."""
    if any(answer["answer"] not in _RANK for answer in answers_of(report)):
        return None
    status = report.get("medicine_status")
    return status if status in _BAD_NEWS else None


def tally(answers: list[dict], heard: str | None = None) -> tuple[str, list[str], list[str]]:
    """The status, the medicines taken and those still to take, from one answer per dose.

    "Taken" needs an answer for every dose, and it must be that one. A medicine counts as taken
    only if every dose of it was. `heard` is bad news that names no dose.
    """
    by_name: dict[str, tuple[str, set[str]]] = {}
    for given in (a for a in answers if a["answer"] != DUE_LATER):
        _, said = by_name.setdefault(given["name"].casefold(), (given["name"], set()))
        said.add(given["answer"])
    taken = [name for name, said in by_name.values() if said == {"took it"}]
    pending = [name for name, said in by_name.values() if said & _NOT_YET]
    said = set().union(*(said for _, said in by_name.values()))
    if said & _MISSED:
        status = "partial" if "took it" in said else "missed"
    elif "will take it later" in said:
        status = "pending"
    elif said == {"took it"}:
        status = "taken"
    else:
        status = heard if heard in _BAD_NEWS else "unknown"
    return status, taken, pending


# --- across calls -----------------------------------------------------------------


def asked_before(calls: list[dict], reminders: list[dict], timezone: str | None) -> list[dict]:
    """What earlier calls know of each dose, and on which days one of them asked about it.

    A call saved without days gets them here.
    """
    known: list[dict] = []
    asked_on: dict[tuple, set[str]] = {}

    def dose_of(answer: dict) -> tuple:
        return answer["name"].casefold(), answer["dose"], answer["day"]

    for call in sorted(calls, key=lambda call: parse_iso(call["created_at"])):
        if given := answers_of(call.get("extracted_data") or {}):
            given = with_days(given, call["created_at"], reminders, timezone)
            known = newer_wins(known, given)
            day = _care_day(to_local(parse_iso(call["created_at"]), timezone)).isoformat()
            for answer in given:
                if answer["answer"] != DUE_LATER:  # spoken of before its time: not yet asked
                    asked_on.setdefault(dose_of(answer), set()).add(day)
    return [answer | {"asked_on": sorted(asked_on.get(dose_of(answer), ()))} for answer in known]


def settle(
    report: HealthReport,
    called_at: datetime,
    reminders: list[dict],
    earlier: list[dict],
    heard_out: bool = True,
    responded: Collection[Dose] = (),
) -> HealthReport:
    """Give each answer of a call its day, and count the doses it did not answer.

    `called_at` is on the parent's clock and `earlier` is what `asked_before` gave before the
    call. A call that broke off (`heard_out` false) asked nothing that can be held to be
    unanswered. Only the live agenda can close a question without a negative report.
    """
    _, asked = to_call(reminders, called_at, earlier)
    answers = [a.model_dump() | {"answer": NO_ANSWER} if a.answer == "took it" else a.model_dump()
               for a in report.medicine_answers]
    first, second = _Reading(), _Reading()
    dated_answers = _dated_together(answers, called_at, asked, reminders, reading=first)
    if report._retry_answers:
        retry = [a.model_dump() for a in report._retry_answers]
        dated_retry = _dated_together(retry, called_at, asked, reminders, reading=second)
        dated_answers = newer_wins(dated_retry, dated_answers)

    # Two readings of the same utterance are not successive updates. Keep
    # agreements and independently identified answers, never union disagreements.
    disputed = {dose for dose in first.positions.keys() & second.positions.keys()
                if first.positions[dose] != second.positions[dose]}
    if disputed or first.unresolved or second.unresolved:
        from app.services.call_notes import FOLLOW_UP

        dated_answers = [a for a in dated_answers
                         if not any(_same_dose(a, d.answer(NO_ANSWER)) for d in disputed)]
        # The aggregate status also came from undated evidence. Recompute it
        # from surviving occurrences so it cannot charge today's score.
        report = report.model_copy(update={
            "medicine_status": "unknown",
            "concerns": list(dict.fromkeys([*report.concerns, FOLLOW_UP])),
        })
    given = [a for a in dated_answers
             if a["answer"] in _MISSED or a["answer"] in (LATER, DUE_LATER)]
    for dose in responded:
        if dose in asked and not any(_same_dose(a, dose.answer(NO_ANSWER)) for a in given):
            given.append(dose.answer(NOT_VERIFIED))
    if not asked and not given:  # nothing is known by dose: the report stands, but for "taken"
        # Its own answers go too: an unproven "took it" left among them would be drawn as taken.
        report = report.model_copy(update={"medicine_answers": []})
        if report.medicine_status != "taken" and not report.medicines_taken:
            return report
        status = "unknown" if report.medicine_status == "taken" else report.medicine_status
        return report.model_copy(update={"medicine_status": status, "medicines_taken": []})
    silent = [
        dose.answer(NO_ANSWER)
        for dose in asked
        if heard_out and not any(_same_dose(a, dose.answer(NO_ANSWER)) for a in given)
    ]
    heard = None if any(a["answer"] not in _RANK for a in given) else report.medicine_status
    return _with_medicines(report, given + silent, heard)


def _with_medicines(report: HealthReport, answers: list[dict], heard: str | None) -> HealthReport:
    status, taken, pending = tally(answers, heard)
    return HealthReport.model_validate(
        report.model_dump()
        | {
            "medicine_status": status,
            "medicines_taken": taken,
            "medicines_pending": pending,
            "medicine_answers": answers,
        }
    )


def by_day(report: HealthReport, call_day: str) -> dict[str, HealthReport]:
    """A call's report as the days it is about: each answer goes to the day of its dose.

    The call's own day keeps the rest of the report. Another day gets its medicines only.
    """
    answers = [answer.model_dump() for answer in report.medicine_answers]

    def day_of(answer: dict) -> str:
        if answer["answer"] == DUE_LATER:  # nothing has happened to it yet
            return call_day
        return answer.get("day") or call_day

    days = {day_of(answer) for answer in answers} - {call_day}
    if not days:
        return {call_day: report}
    mine = [answer for answer in answers if day_of(answer) == call_day]
    parts = {call_day: _with_medicines(report, mine, unexplained(report.model_dump()))}
    for day in sorted(days):
        theirs = [answer for answer in answers if day_of(answer) == day]
        parts[day] = _with_medicines(HealthReport(), theirs, None)
    return parts
