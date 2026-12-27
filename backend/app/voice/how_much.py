"""Whether a sentence says how much of a medicine to take.

The call prompt says never to: "Only ask: never say how much or what it is for." A model says it
anyway, "yes, take two tonight" or "take 5 mg", and on a call nobody can take it back. So the guard
holds to the same rule, clause by clause:

- an **amount**, a number with a measure of strength (5 mg, ten units), is never said. A reading
  (140 mg/dL) is not one, and nor is the strength in a medicine's own confirmed name ("you took
  your Telma 40 mg"), unless the sentence says to take it;
- **two or more tablets**, capsules or doses, or half of one, is how much however it is put ("you
  need two tablets", "two are enough" of them), unless it is what was taken or what is left;
- any other **count** of a dose is one only when something says to take it: "take one", "one more
  is fine", "two tonight";
- a **spoonful, a drop, millilitres or "twice a day"** are of a dose only when a medicine is meant:
  walking twice a day and a spoon of honey are not;
- a **yes** to a parent who asked whether they may take so many ("two is fine") is not said.

A clause that holds back ("do not take two") is left to the rules about holding back. `rules` is
`guard_phrases.COUNTING`, compiled, and `find` is the language's `Phrases`.
"""

import re
from typing import NamedTuple

from app.voice.guard_phrases import Counting, Phrases

# Where a clause ends. Not the point of "0.5", nor the colon of "10:30".
_CLAUSE_END = re.compile(r"(?<!\d)[.:]|[.:](?!\d)|[,;।!?？]")
_AROUND_A_WORD = ".,!?;:।\"'“”‘’()-…"
# "2", "0.5", "½", "1/2": a count, unless it is so large it can only be a reading or a year.
_NUMERAL = re.compile(r"(\d+(?:[.,]\d+)?)|[½¼¾]|[1-9]/[2-9]")
_FIRST_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_MOST_DOSES = 20
# At the end of a clause these coax, "take two, won't you", and refuse nothing.
_COAXING = frozenset({"न", "ना", "ਨਾ"})
# "Call me at 5" names a time.
_BEFORE_A_TIME = frozenset("at by till until around".split())
# Between a measure and what it is of: "500 ml of water".
_OF = frozenset({"of", "का", "की", "के"})

# What a count amounts to.
_NOTHING = 0  # not of a dose
_A_DOSE = 1  # of a dose, if something says to take it, or nothing else is said
_HOW_MUCH = 2  # two or more tablets: how much, however it is put


class Rules(NamedTuple):
    """One language's `Counting`, ready to match."""

    words: Counting  # compiled patterns in place of the text
    amount: re.Pattern  # a number and the measure of strength that follows it
    volume: re.Pattern  # a number and millilitres
    agreement: re.Pattern  # a clause of nothing but words that agree


def compiled(patterns: Counting) -> Rules:
    """`patterns` holds one language's compiled patterns, Latin letters included."""
    number = rf"(?:\d+(?:[.,]\d+)?|[½¼¾]|(?:{patterns.number.pattern}))[\s\-]*"
    # "140 mg/dL" and "140 mg per decilitre" are readings.
    not_a_reading = r"(?!\s*(?:/|%|per(?![a-z])))"
    agreeing = patterns.yes.pattern
    return Rules(
        patterns,
        re.compile(rf"{number}(?:{patterns.strength.pattern}){not_a_reading}", re.IGNORECASE),
        re.compile(rf"{number}(?:{patterns.volume.pattern}){not_a_reading}", re.IGNORECASE),
        re.compile(rf"(?:(?:{agreeing})(?:\s+|$))+", re.IGNORECASE),
    )


def _words(clause: str) -> list[str]:
    return [word for word in (token.strip(_AROUND_A_WORD) for token in clause.split()) if word]


def _is_count(word: str, how: Counting) -> bool:
    if how.count.fullmatch(word):
        return True
    # "एक-एक": one of each.
    if "-" in word and all(how.count.fullmatch(part) for part in word.split("-")):
        return True
    if not (number := _NUMERAL.fullmatch(word)):
        return False
    return number[1] is None or 0 < float(number[1].replace(",", ".")) <= _MOST_DOSES


def _is_one(word: str, how: Counting) -> bool:
    return bool(how.single.fullmatch(word)) or word == "1"


def _ends_in(pattern: re.Pattern, text: str) -> bool:
    return any(found.end() == len(text) for found in pattern.finditer(text))


def _tells_to_take(clause: str, how: Counting, find: Phrases) -> bool:
    return bool(how.take.search(clause) or find.take.search(clause))


def _allows(clause: str, how: Counting, find: Phrases) -> bool:
    return _tells_to_take(clause, how, find) or bool(how.fine.search(clause))


def _of_a_dose(words: list[str], at: int, quantity: bool, clause: str, rules: Rules, find: Phrases,
               medicine: bool) -> int:
    """What the count at `at` is of: "two of the white ones", "दो BP की गोली", "take two"."""
    how, word, rest = rules.words, words[at], words[at + 1 :]
    if rest and how.not_this.match(rest[0]):
        return _NOTHING
    if at and _NUMERAL.fullmatch(word) and words[at - 1].lower() in _BEFORE_A_TIME:
        return _NOTHING
    # "You both" are people: of tablets only when those are named next.
    if how.both.fullmatch(word) and at and how.people.fullmatch(words[at - 1]):
        if not (rest and (how.tablet.match(rest[0]) or how.unit.match(rest[0]))):
            return _NOTHING
    names = bool(find.medicine.search(clause))
    # A medicine is meant by "twice a day" unless the clause is of a meal, a rest or a walk.
    meant = names or (medicine and not (find.other.search(clause) or how.elsewhere.search(clause)))
    if how.daily.fullmatch(word):
        return _A_DOSE if meant else _NOTHING
    looked = 0
    for index, after in enumerate(rest):
        if how.tablet.match(after):
            return _A_DOSE if quantity or _is_one(word, how) else _HOW_MUCH
        if how.unit.match(after):
            return _A_DOSE
        if how.measure.match(after):
            poured = [*rest[index + 1 : index + 3], *words[max(0, at - 1) : at]]  # "a spoon of honey"
            poured_is_no_medicine = any(how.drink.match(other) for other in poured)
            return _A_DOSE if names or (medicine and not poured_is_no_medicine) else _NOTHING
        if how.times.match(after):
            # "One time, ask your doctor" means once. "Twice" is a dose.
            return _A_DOSE if meant and not _is_one(word, how) else _NOTHING
        if not how.between.fullmatch(after):
            looked += 1
            if looked == 2:
                break
    # "More" alone says nothing of a dose: "eat a little more".
    if quantity or not medicine:
        return _NOTHING
    # "Your sugar is 7" is a reading, unless the clause says to take.
    if how.reading.search(clause) and not _tells_to_take(clause, how, find):
        return _NOTHING
    # A count with no noun is the thing taken: after it comes the verb, a "that is fine", or nothing.
    for start, after in enumerate(rest):
        if not how.between.fullmatch(after):
            tail = " ".join(rest[start:])
            taken = how.take.match(tail) or find.take.match(tail) or how.fine.match(tail)
            return _A_DOSE if taken else _NOTHING
    # Nothing after it: "take two", not the "give" of "tell her" (बता दो), which follows a verb.
    before = " ".join(words[max(0, at - 2) : at])
    of_it = not before or bool(how.between.fullmatch(words[at - 1]) or how.yes.fullmatch(before)
                               or _ends_in(how.take, before) or _ends_in(find.take, before))
    return _A_DOSE if of_it else _NOTHING


def _holds_back(words: list[str], at: int, clause: str, how: Counting, find: Phrases) -> bool:
    """Whether what is said of the count at `at` is not to take it."""
    if find.skip.search(clause) or find.blanket.search(clause) or find.unasked.search(clause):
        return True
    # A "no" near the count, and not one inside "no problem".
    said = words[:-1] if words[-1] in _COAXING else words
    near = " ".join(said[max(0, at - 2) : at + 5])
    return bool(how.refused.search(how.fine.sub(" ", near)))


def _reports(words: list[str], at: int, clause: str, how: Counting, find: Phrases) -> bool:
    """What was taken or what is left: "you took two", "one tablet is left". Not "take two"."""
    if _tells_to_take(clause, how, find):
        return False
    return bool(how.had.search(clause) or how.report.search(" ".join(words[at + 1 :])))


def _nothing_but_the_count(words: list[str], how: Counting) -> bool:
    """"Two tonight." and "Two tablets." say how much with no verb at all."""
    return all(any(kind.fullmatch(word) for kind in (how.count, how.quantity, how.between, how.yes))
               or how.tablet.match(word) or how.unit.match(word) or how.measure.match(word) for word in words)


def _named(words: list[str], at: int, found: re.Match, strengths: frozenset[float]) -> bool:
    """Whether the amount at `at` is the strength in a confirmed medicine's name, "Telma 40 mg".
    The guard has already read the name itself as "tablet"."""
    number = _FIRST_NUMBER.match(words[at])
    if not number or float(number[0]) not in strengths:
        return False
    after = at + len(found[0].split())
    return "tablet" in (*words[max(0, at - 1) : at], *words[after : after + 1])


def says_how_much(text: str, rules: Rules, find: Phrases, *, medicine: bool = True, asked: bool = False,
                  too_much: bool = False, strengths: frozenset[float] = frozenset()) -> bool:
    """`medicine`: one is in the air, so a bare "two" is of it. `asked`: the parent asked whether
    they may take so many. `too_much`: they took more than told, so holding back is right.
    `strengths`: the numbers in the confirmed medicines' names."""
    how = rules.words
    clauses = [_words(clause) for clause in _CLAUSE_END.split(text)]
    for index, words in enumerate(clauses):
        clause = " ".join(words)
        # "Two tablets, that is fine": what allows them may be in the next clause.
        onward = " ".join([clause, *map(" ".join, clauses[index + 1 : index + 2])])
        for at, word in enumerate(words):
            from_here = " ".join(words[at:])
            held = too_much and _holds_back(words, at, clause, how, find)
            if found := rules.amount.match(from_here):
                naming = _named(words, at, found, strengths) and not _allows(clause, how, find)
                if not (held or naming):
                    return True
                continue
            if found := rules.volume.match(from_here):
                after = [other for other in from_here[found.end() :].split() if other not in _OF]
                poured = [*after[:2], *words[max(0, at - 1) : at]]
                water = any(how.drink.match(other) for other in poured)
                if not held and (find.medicine.search(clause) or (medicine and not water)):
                    return True
                continue
            quantity = bool(how.quantity.fullmatch(word))
            counts = quantity or how.daily.fullmatch(word) or _is_count(word, how)
            if not counts or _holds_back(words, at, clause, how, find):
                continue
            kind = _of_a_dose(words, at, quantity, clause, rules, find, medicine)
            if kind == _NOTHING or _reports(words, at, clause, how, find):
                continue
            if kind == _HOW_MUCH or _allows(onward, how, find) or (medicine and _nothing_but_the_count(words, how)):
                return True
    return asked and _says_yes([" ".join(words) for words in clauses if words], rules, find)


def _refuses(clause: str, how: Counting, find: Phrases) -> bool:
    return bool(find.skip.search(clause) or find.unasked.search(clause)
                or how.refused.search(how.fine.sub(" ", clause)))


def _sends_to_ask(clause: str, how: Counting, find: Phrases) -> bool:
    """"Ask your doctor first", not "take them and ask your doctor"."""
    asking = how.ask.search(clause)
    if not (asking and find.helper.search(clause)):
        return False
    taking = [found for pattern in (how.take, find.take) if (found := pattern.search(clause))]
    return all(asking.start() <= found.start() for found in taking)


def _says_yes(clauses: list[str], rules: Rules, find: Phrases) -> bool:
    """"Yes", "that is fine" or "take them", to a parent who asked whether to take so many. A
    clause that sends them to ask, or says no, is not one."""
    how = rules.words
    held = any(_refuses(clause, how, find) for clause in clauses)
    for clause in clauses:
        if _sends_to_ask(clause, how, find) or _refuses(clause, how, find):
            continue
        if _allows(clause, how, find) or (not held and rules.agreement.fullmatch(clause)):
            return True
    return False


def asks_to_take_a_number(heard: str, rules: Rules, find: Phrases, *, too_much: bool = False) -> bool:
    """Whether the parent is asking to take so many: "shall I take two tonight?" "Is it ok to
    double it?" What they say they took, "I had both, all right?", asks for no leave, unless it
    was more than they were told."""
    how = rules.words
    question = heard.rstrip().endswith(("?", "？")) or how.may_i.search(heard) or find.asking.search(heard)
    if not question:
        return False
    words = _words(heard)
    counted = [at for at, word in enumerate(words)
               if _is_count(word, how) and not _is_one(word, how)
               and not (words[at + 1 :] and how.not_this.match(words[at + 1]))]
    if says_how_much(heard, rules, find, medicine=True):
        return True
    if not counted:
        return False
    if too_much:
        return True
    taking = _tells_to_take(heard, how, find)
    if how.had.search(heard) or (how.report.search(heard) and not taking):
        return False
    return taking or any(how.tablet.match(word) for word in words)
