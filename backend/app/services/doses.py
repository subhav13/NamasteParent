"""A dose is a medicine, a meal and a day, and everything about medicines is kept that way.

Which doses a call has to ask about, which have been answered, and what the answers add up to
are all decided here. The prompt, the scores, the merging of two calls and the family's card
read the result, so they cannot disagree.

An answer is a dict as a note stores it: name, dose (the meal), answer and, given here by code
from the meal and the time of the call, the day. `NO_ANSWER` marks a dose a call had to ask
about and did not hear of.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.schemas import HealthReport
from app.services.dose_times import POSSIBLE_FROM, SLOTS
from app.services.reminders import running
from app.utils.scheduling import DAY_STARTS_HOUR, parse_iso, to_local

# One call a day asks about each dose once: everything that came due since the same time yesterday.
LOOK_BACK = timedelta(hours=24)
MAX_MEDICINES = 8  # more would turn a chat into a checklist
ANY_MEAL = "not said"
NO_ANSWER = "no answer"
# An answer that closes the matter. "Will take it later" does not: the next call asks again.
SETTLED = frozenset({"took it", "forgot it", "refused it"})
# The parent did not take it and is not about to: forgetting is as much a miss as refusing.
_MISSED = frozenset({"forgot it", "refused it"})
_NOT_YET = frozenset({"forgot it", "will take it later"})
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
_STRENGTH = re.compile(r"\d+(?:\.\d+)?\s*(?:mg|mcg|µg|g|ml|iu|units?)\b")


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


def due(reminders: list[dict], local: datetime) -> Due:
    """Every confirmed dose whose time came in the last day, on the parent's clock."""
    now = local.replace(tzinfo=None)  # wall clock times: a dose is due by the clock on the wall
    found: dict[tuple, tuple[Dose, list[str]]] = {}
    for reminder in reminders:
        if reminder["kind"] != "medicine":
            continue
        for day in (now.date() - timedelta(days=1), now.date()):
            for slot, (hour, minute) in SLOTS.items():
                at = datetime.combine(day, time(hour, minute))
                if slot in reminder["slots"] and running(reminder, day) and now - LOOK_BACK < at <= now:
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


def outstanding(doses: Due, answers: list[dict]) -> Due:
    """The doses nothing has settled yet."""
    return {dose: slots for dose, slots in doses.items() if not _answer_to(dose, answers)}


def _when(slot: str, day: date, today: date) -> str:
    relation, _, meal = slot.rpartition("_")
    named = (_TODAY if day == today else _YESTERDAY)[meal]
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
    return re.findall(r"[^\W_]+", _STRENGTH.sub(" ", name.casefold()))


def _one_slip(one: str, other: str) -> bool:
    """One letter put wrong, left out or added."""
    if abs(len(one) - len(other)) > 1:
        return False
    short, long = sorted((one, other), key=len)
    at = next((i for i, letter in enumerate(short) if letter != long[i]), len(short))
    return short[at + (len(short) == len(long)) :] == long[at + 1 :]


def _close(one: list[str], other: list[str]) -> bool:
    """One slip of spelling apart, as a model makes: "Medformin" for "Metformin"."""
    joined, others = "".join(one), "".join(other)
    # A number or a single letter is what tells two medicines apart: B6 and B12, vitamin B and D.
    marks = [
        [word for word in words if len(word) <= 2 or any(c.isdigit() for c in word)]
        for words in (one, other)
    ]
    return marks[0] == marks[1] and min(len(joined), len(others)) >= 5 and _one_slip(joined, others)


def confirmed_name(said: str, names: list[str]) -> str:
    """The confirmed medicine meant by `said`, when exactly one is. Else the name as it was said."""
    known = {name.casefold(): name for name in names}
    if said.casefold() in known:
        return known[said.casefold()]
    mine = _words(said)
    same = [name for name in known.values() if "".join(_words(name)) == "".join(mine)]
    found = same or [name for name in known.values() if _close(mine, _words(name))]
    return found[0] if len(found) == 1 else said


# --- answers ---------------------------------------------------------------------


def dated(answer: dict, called_at: datetime, asked: Iterable[Dose], names: list[str]) -> dict:
    """An answer with its day, and the confirmed name of its medicine where one is meant.

    It is about the newest dose the call asked about that fits. A dose nobody asked about is the
    latest one that can have been taken: last night's, if dinner cannot have been eaten yet.
    """
    if answer.get("day"):
        return answer
    name, meal = confirmed_name(answer["name"], names), answer["dose"]
    fits = [
        dose
        for dose in asked
        if dose.name.casefold() == name.casefold() and meal in (ANY_MEAL, dose.meal)
    ]
    if fits:
        newest = max(fits, key=lambda dose: (dose.day, _MEAL_ORDER.index(dose.meal)))
        meal, day = newest.meal, newest.day
    else:
        now = called_at.replace(tzinfo=None)
        if meal == ANY_MEAL:
            day = (now - timedelta(hours=DAY_STARTS_HOUR)).date()
        else:
            day = now.date() - timedelta(days=now.time() < POSSIBLE_FROM[meal])
    return {**answer, "name": name, "dose": meal, "day": day.isoformat()}


def with_days(
    answers: list[dict], created_at: str | datetime, reminders: list[dict], timezone: str | None
) -> list[dict]:
    """A saved call's answers with their days: a call saved without them gets them here."""
    at = to_local(parse_iso(created_at), timezone)
    asked = due(reminders, at)
    names = [r["title"] for r in reminders if r["kind"] == "medicine"]
    return [dated(answer, at, asked, names) for answer in answers]


def newer_wins(older: list[dict], newer: list[dict]) -> list[dict]:
    """Two calls' answers as one. A newer answer replaces an older one about the same dose.

    Hearing nothing of a dose replaces nothing.
    """
    heard = [new for new in newer if new["answer"] != NO_ANSWER]
    kept = [old for old in older if not any(_same_dose(old, new) for new in heard)]
    silent = [
        new
        for new in newer
        if new["answer"] == NO_ANSWER and not any(_same_dose(old, new) for old in kept)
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
    if any(answer["answer"] != NO_ANSWER for answer in answers_of(report)):
        return None
    status = report.get("medicine_status")
    return status if status in _BAD_NEWS else None


def tally(answers: list[dict], heard: str | None = None) -> tuple[str, list[str], list[str]]:
    """The status, the medicines taken and those still to take, from one answer per dose.

    "Taken" needs an answer for every dose, and it must be that one. A medicine counts as taken
    only if every dose of it was. `heard` is bad news that names no dose.
    """
    by_name: dict[str, tuple[str, set[str]]] = {}
    for given in answers:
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


def answered(calls: list[dict], reminders: list[dict], timezone: str | None) -> list[dict]:
    """The doses that earlier calls settled. A call saved without days gets them here."""
    known: list[dict] = []
    for call in sorted(calls, key=lambda call: parse_iso(call["created_at"])):
        if given := answers_of(call.get("extracted_data") or {}):
            known = newer_wins(known, with_days(given, call["created_at"], reminders, timezone))
    return [answer for answer in known if answer["answer"] in SETTLED]


def _dated_together(
    report: HealthReport, called_at: datetime, asked: Due, names: list[str]
) -> list[dict]:
    """One call's answers, dated. Those that name their meal go first, so that one that does not
    cannot take their dose from them, and hide that it was forgotten."""
    found: dict[tuple, dict] = {}
    answers = [answer.model_dump() for answer in report.medicine_answers]
    for answer in sorted(answers, key=lambda answer: answer["dose"] == ANY_MEAL):
        free = [
            dose
            for dose in asked
            if answer["dose"] != ANY_MEAL
            or not any(_same_dose(one, dose.answer(NO_ANSWER)) for one in found.values())
        ]
        one = dated(answer, called_at, free, names)
        # Two answers about one dose are one: the last counts.
        found[one["name"].casefold(), one["dose"], one["day"]] = one
    return list(found.values())


def settle(
    report: HealthReport,
    called_at: datetime,
    reminders: list[dict],
    earlier: list[dict],
    heard_out: bool = True,
) -> HealthReport:
    """Give each answer of a call its day, and count the doses it did not answer.

    `called_at` is on the parent's clock and `earlier` is what `answered` gave before the call.
    A call that broke off (`heard_out` false) asked nothing that can be held to be unanswered.
    """
    asked = outstanding(due(reminders, called_at), earlier)
    names = [r["title"] for r in reminders if r["kind"] == "medicine"]
    given = _dated_together(report, called_at, asked, names)
    if not asked and not given:  # nothing is known by dose: the report stands as it is
        return report
    silent = [
        dose.answer(NO_ANSWER)
        for dose in asked
        if heard_out and not any(_same_dose(a, dose.answer(NO_ANSWER)) for a in given)
    ]
    heard = None if given else report.medicine_status
    status, taken, pending = tally(given + silent, heard)
    return HealthReport.model_validate(
        report.model_dump()
        | {
            "medicine_status": status,
            "medicines_taken": taken,
            "medicines_pending": pending,
            "medicine_answers": given + silent,
        }
    )
