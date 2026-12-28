"""What one call asks about, and what the clock allows its note to say.

The prompt, the trends and the reading of the transcript all take the time of day from here,
so they cannot disagree about whether it was time for lunch.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, time

from app.schemas import HealthReport
from app.services import doses, reminders
from app.services.dose_times import POSSIBLE_FROM
from app.utils.scheduling import DAY_STARTS_HOUR


@dataclass(frozen=True)
class Meal:
    name: str
    possible_from: time  # the earliest it can have been eaten
    due_from: time  # from when it is fair to ask, and to call it skipped


DAY_STARTS = time(DAY_STARTS_HOUR)
MEALS = (
    Meal("breakfast", POSSIBLE_FROM["breakfast"], time(10)),
    Meal("lunch", POSSIBLE_FROM["lunch"], time(14, 30)),
    Meal("dinner", POSSIBLE_FROM["dinner"], time(21)),
)
# From when a day's medicines are expected to be known, in the trends.
MEDICINES_DUE_FROM = time(10)


def _before(local: datetime, moment: time) -> bool:
    """Whether the day a call is booked to had not reached `moment` yet.

    Before the day starts again the call closes the day before, when everything had.
    """
    return DAY_STARTS <= local.time() < moment


def not_yet_due(local: datetime) -> set[str]:
    """The topics it is too early to expect an answer about."""
    early = {meal.name for meal in MEALS if _before(local, meal.due_from)}
    return early | ({"medicines"} if _before(local, MEDICINES_DUE_FROM) else set())


def settle(
    report: HealthReport, called_at: datetime, parent: dict | None = None, heard_out: bool = True,
    responded: Collection[doses.Dose] = (),
) -> HealthReport:
    """What the clock and the confirmed medicines allow the note of a call to say.

    The model fills in meals nobody mentioned: a lunch "skipped" at half past ten, or a morning
    tablet listed as dinner. Each answer about a medicine gets its day, and a dose the call had
    to ask about is not known until it is answered. `called_at` is the time on the parent's
    clock, `parent` what the call knew of them, and `heard_out` is false for a call that broke
    off before it can be held to have asked anything.
    """
    early = not_yet_due(called_at)
    changes: dict = {
        "skipped_meals": [m for m in report.skipped_meals if m.lower() not in early]
    }
    for meal in MEALS:
        if _before(called_at, meal.possible_from):
            changes[f"{meal.name}_items"] = []
    parent = parent or {}
    return doses.settle(
        report.model_copy(update=changes),
        called_at,
        parent.get("reminders") or [],
        parent.get("doses_asked") or [],
        heard_out,
        responded,
    )


def takes_medicines(parent: dict) -> bool:
    """The family ticked it, or confirmed a medicine that is running."""
    return bool(parent.get("takes_medications") or parent.get("medicines_confirmed"))


@dataclass(frozen=True)
class CallPlan:
    topics: tuple[str, ...]  # in a natural order; a meal that is due says so
    known: tuple[str, ...]  # what earlier calls today established
    not_yet: tuple[str, ...]  # meals it is too early to ask about
    medicines: tuple[str, ...]  # doses to ask about by name
    visit: str  # a confirmed visit in the next few days
    no_medicines: bool  # there is nothing to say about medicines at all
    questions: tuple[str, ...] = ()  # the family's own, at most two, asked after the medicines


def _known_today(parent: dict) -> list[str]:
    """What earlier calls today already established, from the daily metrics row."""
    row = parent.get("today_metrics") or {}
    known = list((row.get("coverage_report") or {}).get("known_today") or [])
    report = row.get("raw_report") or {}
    return known + [
        f"{topic.title()} discussed" for topic in ("sleep", "mood") if report.get(f"{topic}_score")
    ]


def plan_call(parent: dict, local: datetime) -> CallPlan:
    """`local` is the time on the parent's clock."""
    known = _known_today(parent)
    covered = " ".join(known).lower()
    open_meals = [meal for meal in MEALS if meal.name not in covered]
    due_meals = [meal.name for meal in open_meals if local.time() >= meal.due_from]
    not_yet = [meal.name for meal in open_meals if local.time() < meal.due_from]

    # Only what the family confirmed is ever in here, never what was merely read.
    confirmed = parent.get("reminders") or []
    today = local.date()
    answers = parent.get("doses_asked") or []
    due, asked = doses.to_call(confirmed, local, answers)
    medicines = doses.to_ask(asked, today)
    visit = reminders.upcoming_follow_up(confirmed, local)
    takes = takes_medicines(parent)
    settled = "medicine taken" in covered
    if due:
        # With doses to go by, each is named: "Medicine taken" could contradict the ones asked.
        known = [entry for entry in known if not entry.startswith("Medicine")]
        known += doses.already_answered(due, answers, today)
        settled = not asked

    # Already through the gate, when the call's context was read (`questions.for_call`).
    questions = tuple(q["text"] for q in parent.get("questions") or [])[:2]

    topics = ["wellbeing", *([] if "sleep" in covered else ["sleep"])]
    topics += [f"{meal} (due)" for meal in due_meals]
    if medicines or (takes and not settled):
        topics.append("medicines")
    if questions:
        topics.append("their child's questions")
    if visit:
        topics.append("the coming visit")
    topics.append("activity")
    return CallPlan(
        topics=tuple(topics),
        known=tuple(known),
        not_yet=tuple(not_yet),
        medicines=tuple(medicines),
        visit=visit,
        no_medicines=not takes and not medicines,
        questions=questions,
    )
