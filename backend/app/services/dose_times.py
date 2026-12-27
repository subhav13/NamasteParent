"""When a medicine is due, worked out from what a prescription prints. No model decides this.

What is not understood is left for the family to choose, and they confirm the rest.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, time

from app.utils.scheduling import DAY_STARTS_HOUR

# Each time of day, and the local time after which it makes sense to ask about it.
SLOTS = {
    "before_breakfast": (8, 30),
    "after_breakfast": (9, 30),
    "before_lunch": (13, 30),
    "after_lunch": (14, 30),
    "before_dinner": (20, 30),
    "after_dinner": (21, 30),
    "bedtime": (22, 30),
}
MEALS = ("breakfast", "lunch", "dinner")
# The earliest each can have been eaten, on the parent's clock.
POSSIBLE_FROM = {
    "breakfast": time(DAY_STARTS_HOUR),
    "lunch": time(11),
    "dinner": time(18),
    "bedtime": time(18),
}

AS_NEEDED, NOT_DAILY, UNCLEAR = "as_needed", "not_daily", "unclear"

_COUNT = r"(?:\d(?:[./]\d+)?|½|¼)"
# "1-0-1": how many at breakfast, lunch, dinner and bedtime.
GRID = re.compile(rf"(?<![\d/]){_COUNT}(?:\s*[-–—+]\s*{_COUNT}){{2,3}}(?![\d/])")
_NEEDED = re.compile(r"\b(sos|prn|s\.o\.s|p\.r\.n)\b|\bas needed\b|\b(if|when) (needed|required)\b|ज़?रूरत|जरूरत")
_RARELY = re.compile(
    r"week|month|altern|every other|fortnight|\beod\b|\bstat\b|\bonly once\b|हफ़?्?त|सप्ताह|महीन"
)
_HOURLY = re.compile(r"\bq\s?\d+\s?h|\d+\s*(hourly|hrly)|every \d+ ?h")
_NAMED = (
    ("breakfast", re.compile(r"\bmorn|\bbreakfast|\ba\.?m\b|\bbbf\b|\babf\b|सुबह|नाश्त")),
    ("lunch", re.compile(r"\b(noon|afternoon|midday|lunch)|दोपहर")),
    ("dinner", re.compile(r"\b(evening|dinner|supper|night|p\.?m\b)|शाम|रात")),
    ("bedtime", re.compile(r"\bh\.?s\b|\bbed ?time|\bsleep|सोने|सोते")),
)
_PER_DAY = (
    (("breakfast", "lunch", "dinner", "bedtime"), r"\bq\.?i\.?d\b|\bq\.?d\.?s\b|\b(four|4) times|चार बार"),
    (MEALS, r"\bt\.?i\.?d\b|\bt\.?d\.?s\b|\bthrice|\b(three|3) times|तीन बार"),
    (("breakfast", "dinner"), r"\bb\.?i\.?d\b|\bb\.?d\b|\btwice|\b(two|2) times|दो बार"),
    (("breakfast",), r"\bo\.?d\b|\bonce\b|\b(one|1) time\b|\bdaily\b|एक बार|रोज़?"),
)
_BEFORE = re.compile(r"\ba\.?c\b|\bbefore\b|\bempty\b|\bbbf\b|पहले|खाली")
_DAYS = re.compile(r"(\d+)\s*(days?|d\b|weeks?|wks?|months?|दिन|हफ़?्?त|सप्ताह|महीन)")
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def western_digits(text: str | None) -> str:
    """The same words with every script's digits as 0 to 9: "१-०-१" is "1-0-1", and its "०" is nil."""
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text or "")


@dataclass
class Timing:
    slots: list[str] = field(default_factory=list)
    note: str = ""  # why there are no slots


def timing(frequency: str | None, food: str | None) -> Timing:
    text = " ".join(western_digits(frequency).lower().split())
    meal = f"{text} {western_digits(food).lower()}"
    if _NEEDED.search(text):
        return Timing(note=AS_NEEDED)
    if _RARELY.search(text):
        return Timing(note=NOT_DAILY)
    if _HOURLY.search(text):
        return Timing(note=UNCLEAR)
    if grid := GRID.search(text):
        doses = re.split(r"\s*[-–—+]\s*", grid[0])
        due = [name for name, dose in zip((*MEALS, "bedtime"), doses) if dose.strip("0./")]
    else:
        due = [name for name, pattern in _NAMED if pattern.search(text)]
        if not due:
            due = next((times for times, pattern in _PER_DAY if re.search(pattern, text)), ())
    if not due:
        return Timing(note=UNCLEAR)
    relation = "before" if _BEFORE.search(meal) else "after"
    return Timing(slots=[n if n == "bedtime" else f"{relation}_{n}" for n in due])


def days(duration: str | None) -> int | None:
    """How many days a course lasts, or None if that is not plainly said."""
    found = _DAYS.search(western_digits(duration).lower())
    if not found:
        return None
    unit = found[2][0]
    size = 7 if unit in "wहस" else 30 if unit in "mम" else 1
    total = int(found[1]) * size
    return total if 1 <= total <= 365 else None


def printed_date(text: str | None) -> date | None:
    """Indian documents print the day first. A date that is not plain is left to the family."""
    text = western_digits(text).strip().lower()
    try:
        if found := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
            return date(int(found[1]), int(found[2]), int(found[3]))
        if found := re.fullmatch(r"(\d{1,2})\s*[-/. ]\s*(\d{1,2})\s*[-/. ]\s*(\d{4}|\d{2})", text):
            day, month, year = map(int, found.groups())
        elif found := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[-\s]+([a-z]{3})[a-z]*\.?,?[-\s]+(\d{4}|\d{2})", text):
            day, month, year = int(found[1]), _MONTHS.index(found[2]) + 1, int(found[3])
        else:
            return None
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None
