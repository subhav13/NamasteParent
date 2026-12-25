"""Which confirmed medicines and visits a call brings up, and in what words."""

from datetime import date, datetime, timedelta

from app.services.dose_times import SLOTS

# One call a day asks about each dose once: everything that came due since the same time yesterday.
LOOK_BACK = timedelta(hours=24)
FOLLOW_UP_DAYS = 3
MAX_MEDICINES = 8  # more would turn a chat into a checklist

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


def _dose(slot: str, today: bool) -> str:
    relation, _, meal = slot.rpartition("_")
    day = (_TODAY if today else _YESTERDAY)[meal]
    return f"{day} {relation} {meal}" if relation else f"{day} at bedtime"


def _running(reminder: dict, day: date) -> bool:
    ends_on = reminder["ends_on"]
    return reminder["starts_on"] <= day.isoformat() and (not ends_on or day.isoformat() <= ends_on)


def medicines_due(
    reminders: list[dict], local: datetime, since: datetime | None = None
) -> list[str]:
    """Such as "Metformin (last night after dinner)". The strength is never part of it.

    Doses due at or before `since`, on the same clock, have been answered for already.
    """
    now = local.replace(tzinfo=None)  # wall clock times: a dose is due by the clock on the wall
    after = max(now - LOOK_BACK, since.replace(tzinfo=None) if since else datetime.min)
    due: dict[str, tuple[str, list[str]]] = {}
    for reminder in reminders:
        if reminder["kind"] != "medicine":
            continue
        for day in (now.date() - timedelta(days=1), now.date()):
            for slot, (hour, minute) in SLOTS.items():
                at = datetime(day.year, day.month, day.day, hour, minute)
                if (
                    slot in reminder["slots"]
                    and _running(reminder, day)
                    and after < at <= now
                ):
                    # The same medicine on two prescriptions is asked about once.
                    name = reminder["title"]
                    _, doses = due.setdefault(name.casefold(), (name, []))
                    dose = _dose(slot, day == now.date())
                    if dose not in doses:
                        doses.append(dose)
    return [f"{name} ({', '.join(doses)})" for name, doses in due.values()][:MAX_MEDICINES]


def upcoming_follow_up(reminders: list[dict], local: datetime) -> str:
    """The nearest visit within three days, or nothing."""
    today = local.date()
    visits = []
    for reminder in reminders:
        if reminder["kind"] == "follow_up" and reminder["ends_on"]:
            day = date.fromisoformat(reminder["ends_on"])
            if 0 <= (day - today).days <= FOLLOW_UP_DAYS:
                visits.append((day, reminder["title"]))
    if not visits:
        return ""
    day, note = min(visits)
    when = {0: "today", 1: "tomorrow"}.get((day - today).days, f"on {day:%A}")
    return f"{note or 'visit to the doctor'} ({when})"


def medicine_names(reminders: list[dict], day: date) -> list[str]:
    """Every medicine being taken, due now or not."""
    names = [r["title"] for r in reminders if r["kind"] == "medicine" and _running(r, day)]
    return list({name.casefold(): name for name in names}.values())
