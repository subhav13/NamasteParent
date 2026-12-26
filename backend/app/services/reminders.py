"""Which confirmed visit a call brings up, and which medicines are being taken.

Which doses to ask about is decided in `doses`.
"""

from datetime import date, datetime

FOLLOW_UP_DAYS = 3


def running(reminder: dict, day: date) -> bool:
    ends_on = reminder["ends_on"]
    return reminder["starts_on"] <= day.isoformat() and (not ends_on or day.isoformat() <= ends_on)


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
    names = [r["title"] for r in reminders if r["kind"] == "medicine" and running(r, day)]
    return list({name.casefold(): name for name in names}.values())
