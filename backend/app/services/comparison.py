"""Two readings of one prescription, compared by rules. No model takes part.

Rows are paired by name the way a call matches a medicine, so B6 is never paired with B12. What is
compared is what Asha would ask and what the family checks beside it: the name, the strength, the
times of day and how many at each, and for how many days. "500mg" and "500 mg" agree, and so do
"BD" and "1-0-1". A difference is shown, never settled: the family chooses.
"""

import re
from decimal import Decimal

from app.services import dose_times, doses

# What the second reading of a row keeps beside the first.
OTHER = ("name", "strength", "frequency", "food", "duration", "slots", "timing_note", "days")

_AMOUNT = re.compile(
    r"(\d+(?:\.\d+)?)\s*(mcg|µg|μg|ug|mg|gm|g|ml|iu|units?|%)?(?![^\W\d_])", re.IGNORECASE
)
_FRACTIONS = str.maketrans({"½": "0.5", "¼": "0.25", "¾": "0.75"})
_TO_MILLIGRAMS = {"g": 1000, "gm": 1000, "mcg": Decimal("0.001"), "µg": Decimal("0.001"),
                  "μg": Decimal("0.001"), "ug": Decimal("0.001")}
# How many tablets each time, where the frequency says it in words: "2 tabs".
_EACH_TIME = re.compile(r"(\d+(?:\.\d+)?|half|two|three)\s*(?:tab|tabs|tablets?|caps?|capsules?)\b")
_WORD_COUNTS = {"half": "0.5", "two": "2", "three": "3"}
# How often, for what is not taken daily: "weekly" and "once a week" agree, "monthly" does not.
_PERIODS = (
    ("alternate", re.compile(r"altern|every other|\beod\b")),
    ("fortnight", re.compile(r"fortnight|15 days")),
    ("week", re.compile(r"week|हफ़?्?त|सप्ताह")),
    ("month", re.compile(r"month|महीन")),
    ("once", re.compile(r"\bstat\b|only once")),
)


def _amounts(row: dict) -> list[tuple[Decimal, str | None]]:
    """The strength as numbers with their units, from the strength or else from the name."""
    text = row["strength"].translate(_FRACTIONS)
    if not any(c.isdigit() for c in text):
        text = " ".join(doses.numbers_in_name(row["name"]))
    found = []
    for number, unit in _AMOUNT.findall(text):
        value, unit = Decimal(number), unit.lower().removesuffix("s") or None
        if unit in _TO_MILLIGRAMS:
            value, unit = value * _TO_MILLIGRAMS[unit], "mg"
        found.append((value, unit))
    return found


def _same_strength(first: dict, second: dict) -> bool:
    """The same numbers, and the same units where both say them."""
    one, other = _amounts(first), _amounts(second)
    return len(one) == len(other) and all(
        a == b and (u is None or v is None or u == v) for (a, u), (b, v) in zip(one, other)
    )


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


def _each_time(frequency: str) -> tuple[Decimal, ...]:
    """How many are taken at each time, where that is not one: "2-0-2", "2 tabs" or "½-0-1".
    "1-0-1" and "BD" both say one each."""
    text = frequency.lower()
    if grid := dose_times.GRID.search(text):
        counts = [part.translate(_FRACTIONS) for part in re.split(r"\s*[-–—+]\s*", grid[0])]
    elif words := _EACH_TIME.search(text.translate(_FRACTIONS)):
        counts = [_WORD_COUNTS.get(words[1], words[1])]
    else:
        return ()
    values = tuple(_value(count) for count in counts if count.strip("0./"))
    if len(set(values)) == 1:
        values = values[:1]  # the same each time: "2-0-2" is "2 tabs" twice
    return () if values == (1,) else values


def _value(count: str) -> Decimal:
    top, _, bottom = count.partition("/")
    return Decimal(top) / Decimal(bottom) if bottom else Decimal(top)


def _times(row: dict) -> tuple:
    """What a call would ask of it, and how many each time."""
    note, frequency = row["timing_note"], row["frequency"]
    what = ""
    if note == dose_times.NOT_DAILY:
        what = next(
            (period for period, found in _PERIODS if found.search(frequency.lower())),
            _plain(frequency),
        )
    elif note == dose_times.UNCLEAR:
        what = _plain(frequency)
    return tuple(row["slots"]), note, what, _each_time(frequency)


def differences(first: dict, second: dict) -> list[str]:
    """In what two readings of one line disagree."""
    found = []
    if doses.spelling(first["name"]) != doses.spelling(second["name"]):
        found.append("name")
    if not _same_strength(first, second):
        found.append("strength")
    if _times(first) != _times(second):
        found.append("times")
    if first["days"] != second["days"]:
        found.append("days")
    return found


def _pairs(first: list[dict], second: list[dict]) -> dict[int, int]:
    """Which line of the second reading is which of the first, the surest names first. Where a
    name could be either of two medicines, it is neither."""
    pairs: dict[int, int] = {}
    free = list(range(len(second)))
    for tier in range(3):
        for at, row in enumerate(first):
            if at in pairs:
                continue
            alike = [j for j in free if doses.likeness(row["name"], second[j]["name"]) == tier]
            if len({doses.spelling(second[j]["name"]) for j in alike}) != 1:
                continue
            # One medicine written on two lines: the line that reads alike, else the first.
            pairs[at] = next((j for j in alike if not differences(row, second[j])), alike[0])
            free.remove(pairs[at])
    return pairs


def compare(first: list[dict], second: list[dict]) -> tuple[list[dict], list[str]]:
    """The first reading's rows, each marked with what the second made of it, and the names of the
    lines that only the second saw. No row is added and no value is changed."""
    pairs = _pairs(first, second)
    marked = []
    for at, row in enumerate(first):
        if at not in pairs:
            marked.append(row | {"check": "only_first"})
            continue
        other = second[pairs[at]]
        differs = differences(row, other)
        extra = (
            {"check": "differ", "differs": differs, "other": {key: other[key] for key in OTHER}}
            if differs
            else {"check": "same"}
        )
        marked.append(row | extra)
    also = [row["name"] for j, row in enumerate(second) if j not in pairs.values()]
    return marked, also
