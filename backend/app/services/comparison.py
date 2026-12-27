"""Two readings of one prescription, compared by rules. No model takes part.

Rows are paired by name the way a call matches a medicine, so B6 is never paired with B12. What is
compared is what Asha would ask and what the family checks beside it: the name, the strength, the
times of day and how many at each, and for how many days.

Two readings agree only where their words are the same, or where every word and number of both is
understood and comes to the same: "500mg" and "500 mg", "BD" and "1-0-1". Whatever is left over,
a unit, a word or half a number, is a difference. A false alarm costs a tap. A false "same" tells
a family to stop looking. A difference is shown, never settled: the family chooses.
"""

import re
from fractions import Fraction

from app.services import doses
from app.services.dose_times import MEALS, western_digits

# What the second reading of a row keeps beside the first.
OTHER = ("name", "strength", "frequency", "food", "duration", "slots", "timing_note", "days")

# A number is read whole or not at all: ".5" keeps its point, "1,000" is a thousand, "2,5" is nothing.
_NUMBER = r"(?:(?:\d{1,3}(?:,\d{2,3})*,\d{3}|\d+)(?:\.\d+)?|\.\d+)(?!\d|[.,]\d)"
_END = r"(?![a-z\u0900-\u0963])"  # the word ends here, in Latin or Devanagari letters


def _plain(text: str) -> str:
    """Words as written, but for case, spacing and the script of the digits. Every mark is kept."""
    return " ".join(western_digits(text).casefold().split())


# --- strength --------------------------------------------------------------------

_UNITS = {  # as written: (what it is counted in, how much of it)
    r"mcg|µg|μg|ug|micrograms?": ("mg", Fraction(1, 1000)),
    r"mgm|mgs|mg|milligrams?|मि\.? ?ग्रा\.?|एमजी": ("mg", 1),
    r"gms|gm|g|grams?|ग्राम": ("mg", 1000),
    r"ml|मिली": ("ml", 1),
    r"iu|i\.u\.|units?": ("iu", 1),
    r"%": ("%", 1),
}
_UNIT = "|".join(_UNITS)
_PART = rf"({_NUMBER})\s*(k{_END})?\s*((?:{_UNIT}){_END})?"
_PARTS = re.compile(rf"{_PART}(?:\s*[/+]\s*{_PART})*\s*\.?")


def _amounts(text: str) -> tuple | None:
    """Such as "500 mg" or "30/70", as amounts in their units. None if any of it is not understood.

    A number without a unit takes the next one's, as in "500/125 mg", and else is in milligrams.
    """
    if not text:
        return ()
    if not _PARTS.fullmatch(text):
        return None
    found, unit = [], ("mg", 1)
    for number, thousand, written in reversed(re.findall(_PART, text)):
        unit = next((u for names, u in _UNITS.items() if re.fullmatch(names, written)), unit)
        value = Fraction(number.replace(",", "")) * (1000 if thousand else 1)
        found.append((value * unit[1], unit[0]))
    return tuple(reversed(found))


def _in_name(name: str) -> list:
    """The strengths a name carries, as in "Telma 40" or "Mixtard 30/70". Not the 12 of "B 12"."""
    text = doses._LETTER_NUMBER.sub(r"\1", _plain(name))
    text = re.sub(rf"(?<=\d)\s+(?=(?:{_UNIT}){_END})", "", text)
    found = []
    for written in re.findall(r"(?<![\w.,/+])\.?\d[\w.,/+%]*", text):
        written = written.rstrip(".,/+")
        found += _amounts(written) or (written,)
    return found


def _strength(row: dict) -> tuple:
    """All that a line says of its strength: the strength field, and whatever more the name says."""
    text, named = _plain(row["strength"]), _in_name(row["name"])
    read = _amounts(text)
    if read is None:
        return text, sorted(map(str, named))
    return None, sorted(map(str, read + tuple(n for n in named if n not in read)))


# --- how often, how much, and with food or not ------------------------------------

# A count of one dose: "2", "½", "1½", "1 1/2". Only halves and quarters are fractions.
_FRACTION = r"(?:\d\s?)?[½¼¾]|(?:\d\s)?(?:1/2|1/4|3/4)(?![\d/])"
_COUNT = rf"(?:{_FRACTION}|{_NUMBER})"
_WORD_COUNTS = {"half": Fraction(1, 2), "quarter": Fraction(1, 4), "one": 1, "two": 2, "three": 3}
_SYMBOLS = {"½": Fraction(1, 2), "¼": Fraction(1, 4), "¾": Fraction(3, 4)}
_TIMES = {"once": 1, "one time": 1, "एक": 1, "twice": 2, "two times": 2, "दो": 2, "thrice": 3,
          "three times": 3, "तीन": 3}
_HOW_MANY = r"(?:(?P<n>once|twice|thrice|one time|two times|three times|\d+ times) ?)?"
# "once a week", "every 2 weeks". A bare "1 week" is how long, not how often, and is not read.
_IN_EACH = _HOW_MANY + r"(?:a |per |every |in a )(?:(?P<gap>\d+) )?"
_A_DAY = r"(?: a day| daily| per day)?"
_PER_DAY = (*MEALS, "bedtime")

# Every word that can be understood: (pattern, kind, what it says). The longest match wins.
_WORDS = [
    (re.compile(f"(?:{pattern}){_END}"), kind, value)
    for kind, value, pattern in [
        ("grid", None, rf"(?<![\d/.]){_COUNT}(?:\s*[-–—+]\s*{_COUNT}){{2,3}}(?!\s*[-–—+]\s*[\d½¼¾.])"),
        ("needed", True, r"s\.?o\.?s\.?|p\.?r\.?n\.?|as needed|as required|(?:if|when) (?:needed|required)"),
        ("needed", True, r"(?:ज़|ज़|ज)रूरत (?:होने |पड़ने )?पर"),
        ("every", ("week", 1), _IN_EACH + r"weeks?"),
        ("every", ("week", 1), _HOW_MANY + r"weekly"),
        ("every", ("month", 1), _IN_EACH + r"months?"),
        ("every", ("month", 1), _HOW_MANY + r"monthly"),
        ("every", ("week", 2), _HOW_MANY + r"(?:fortnightly|(?:a |every )?fortnight)"),
        ("every", ("week", 2), r"(?:on |every )?(?:alternate|other) weeks?"),
        ("every", ("day", 2), r"(?:on |every )?(?:alternate|other) days?|every alternate day|eod"),
        ("every", ("day", 1), r"every (?P<gap>\d+) days"),
        ("every", ("once", 1), r"stat|only once|once only"),
        ("every", ("week", 1), r"(?:हफ़्ते|हफ्ते|सप्ताह) में (?P<n>एक|दो|तीन) बार"),
        ("every", ("month", 1), r"महीने में (?P<n>एक|दो|तीन) बार"),
        ("every", ("hour", 1), r"(?:every |q ?)(?P<gap>\d+) ?(?:hours?|hrs?|h)|(?P<gap2>\d+) ?(?:hourly|hrly)"),
        ("a day", 1, rf"o\.?d\.?|once{_A_DAY}|(?:1|one) time{_A_DAY}|(?:दिन में )?एक बार"),
        ("a day", 2, rf"b\.?i?\.?d\.?|twice{_A_DAY}|(?:2|two) times{_A_DAY}|(?:दिन में )?दो बार"),
        ("a day", 3, rf"t\.?i\.?d\.?|t\.?d\.?s\.?|thrice{_A_DAY}|(?:3|three) times{_A_DAY}|(?:दिन में )?तीन बार"),
        ("a day", 4, rf"q\.?i\.?d\.?|q\.?d\.?s\.?|(?:4|four) times{_A_DAY}|(?:दिन में )?चार बार"),
        ("daily", True, r"daily|every day|रोज़ाना|रोजाना|रोज़|रोज"),
        ("daily", "one", r"a day|per day"),  # "3 a day" may mean thrice: only "1 a day" is read
        ("time", "breakfast", r"(?:in the )?(?:morning|a\.?m\.?)|breakfast|सुबह|नाश्ते|नाश्ता"),
        ("time", "lunch", r"(?:in the )?(?:noon|afternoon)|midday|lunch|दोपहर"),
        ("time", "dinner", r"(?:in the |at )?(?:evening|night|p\.?m\.?)|dinner|supper|शाम|रात"),
        ("time", "bedtime", r"h\.?s\.?|(?:at |before )?(?:bed ?time|bed|sleep(?:ing)?)|सोते समय|सोने से पहले"),
        ("food", "before", r"a\.?c\.?|before(?: food| meals?| eating)?|(?:on an |on )?empty stomach"),
        ("food", "before", r"(?:खाने |भोजन )?से पहले|खाली पेट"),
        ("food", "after", r"p\.?c\.?|after(?: food| meals?| eating)?|(?:खाने |भोजन )?के बाद"),
        ("food", "with", r"with (?:food|meals?)|(?:खाने |भोजन )?के साथ"),
        ("food", "before breakfast", r"bbf"),
        ("food", "after breakfast", r"abf"),
        ("count", None, rf"(?P<count>{_COUNT}(?!/)|(?:half|quarter|one|two|three)(?![a-z]))"
                        r"(?:\s*(?P<unit>(?:tabs?|tablets?|caps?|capsules?|ml|units?|iu|puffs?|drops?"
                        r"|spoons?|tsp|गोलियां|गोली)(?![a-z])))?"),
        ("nothing", None, r"and|at|in|the|take|tabs?|tablets?|caps?|capsules?|गोली|और|को|में"),
    ]
]
# Between words. A dash, a plus or a point beside a number is part of it, and is never passed over.
_BETWEEN = re.compile(r"[\s,;()&।]+|\.(?!\d)|[-–—+](?!\s*[\d½¼¾.])")


def _count(written: str) -> Fraction:
    if written in _WORD_COUNTS:
        return Fraction(_WORD_COUNTS[written])
    if written[-1] in _SYMBOLS:
        return Fraction(written[:-1].strip() or 0) + _SYMBOLS[written[-1]]
    whole, _, part = written.replace(",", "").rpartition(" ")
    return Fraction(whole or 0) + Fraction(part)


def _words(text: str) -> list | None:
    """What each word says, in order. None if any of it is not understood."""
    found, at = [], 0
    while at < len(text):
        matches = [(match, kind, value) for pattern, kind, value in _WORDS if (match := pattern.match(text, at))]
        if matches:
            match, kind, value = max(matches, key=lambda m: m[0].end())
            found.append((kind, value, match))
            at = match.end()
        elif between := _BETWEEN.match(text, at):
            at = between.end()
        else:
            return None
    return found


def _schedule(text: str) -> tuple | None:
    """When a medicine is taken and how much each time, or None where that is not wholly plain."""
    found = _words(text)
    if found is None:
        return None
    needed, daily, only_one = False, False, False
    every, a_day, food, grids, meals, counts, order = set(), set(), set(), [], [], [], []
    for kind, value, match in found:
        said = match.groupdict()
        if kind == "needed":
            needed = True
        elif kind == "daily":
            daily, only_one = True, only_one or value == "one"
        elif kind == "a day":
            a_day.add(value)
        elif kind == "every":
            unit, gap = value
            times = said.get("n") or "once"
            gap = int(said.get("gap") or said.get("gap2") or gap)
            every.add((unit, gap, _TIMES.get(times) or int(times.split()[0])))
        elif kind == "food":
            relation, _, meal = value.partition(" ")
            food.add(relation)
            if meal:
                meals.append(meal)
                order.append("meal")
        elif kind == "time":
            meals.append(value)
            order.append("meal")
        elif kind == "count":
            unit = (said["unit"] or "").removesuffix("s")
            counts.append((_count(said["count"]), "" if unit[:3] in ("", "tab", "cap", "गोल") else unit))
            order.append("count")
        elif kind == "grid":
            grids.append([_count(part.strip()) for part in re.split(r"[-–—+]", match[0])])
    if len(every) > 1 or len(a_day) > 1 or len(food) > 1 or len(grids) > 1 or (daily and every):
        return None
    if only_one and any(count != 1 for count, _ in counts):
        return None

    if grids:
        doses_at = {meal: (count, "") for meal, count in zip(_PER_DAY, grids[0]) if count}
        if counts or not doses_at or (meals and set(meals) != set(doses_at)):
            return None
        if a_day and a_day != {len(doses_at)}:
            return None
    else:
        if len(counts) > 1:  # each count beside its own time, the same way round throughout
            pairs = [order[i : i + 2] for i in range(0, len(order), 2)]
            if len(counts) != len(set(meals)) or len(set(map(tuple, pairs))) != 1 or len(set(pairs[0])) != 2:
                return None
            each = counts
        else:
            if counts and meals and order[0] != "count" and order[-1] != "count":
                return None  # "morning 2 tabs, night": is it two at night too?
            each = (counts or [(Fraction(1), "")]) * max(len(meals), 1)
        if a_day or (daily and not meals):
            often = next(iter(a_day), 1)
            if meals and len(set(meals)) != often:
                return None
            if not meals:
                meals = list({1: ("breakfast",), 2: ("breakfast", "dinner"), 3: MEALS, 4: _PER_DAY}[often])
                each = each[:1] * often
        doses_at = dict(zip(meals or [""], each))
    return needed, frozenset(every), frozenset(doses_at.items()), frozenset(food)


def _same_times(first: dict, second: dict) -> bool:
    if (first["slots"], first["timing_note"]) != (second["slots"], second["timing_note"]):
        return False  # the call would not ask the same
    rows = [{key: _plain(row[key]) for key in ("frequency", "food")} for row in (first, second)]
    one, other = (_schedule(f"{row['frequency']} , {row['food']}") for row in rows)
    if one is not None and one == other:
        return True
    food, other_food = (_schedule(row["food"]) or row["food"] for row in rows)
    return rows[0]["frequency"] == rows[1]["frequency"] and food == other_food


# --- for how long ----------------------------------------------------------------

_HOW_LONG = re.compile(
    rf"(?:for |x ?|× ?)?(?P<n>{_NUMBER}) ?(?:(?P<d>days?|d|दिन)|(?P<w>weeks?|wks?|हफ़्त[ेा]|हफ्त[ेा]|सप्ताह)"
    r"|(?P<m>months?|महीन[ेा])|(?P<y>years?|yrs?|साल))(?: तक| के लिए)?\.?"
)


def _how_long(row: dict):
    """A course in days, or else its words as written."""
    text = _plain(row["duration"])
    if not (found := _HOW_LONG.fullmatch(text)):
        return text
    size = 1 if found["d"] else 7 if found["w"] else 30 if found["m"] else 365
    return Fraction(found["n"].replace(",", "")) * size


def differences(first: dict, second: dict) -> list[str]:
    """In what two readings of one line disagree."""
    found = []
    if doses.spelling(first["name"]) != doses.spelling(second["name"]):
        found.append("name")
    if _strength(first) != _strength(second):
        found.append("strength")
    if not _same_times(first, second):
        found.append("times")
    if _how_long(first) != _how_long(second) or first["days"] != second["days"]:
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
