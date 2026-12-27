"""Whether a sentence says how much of a medicine to take.

The call prompt says never to: "Only ask: never say how much or what it is for." A model says it
anyway, "yes, take two tonight" or "take 5 mg", and on a call nobody can take it back. So the guard
holds to the same rule, clause by clause:

- an **amount**, a number with a measure of strength (5 mg, ten units), is never said. A reading
  (140 mg/dL) is not one;
- a **count** of doses is not said as something to do: "take two", "half a tablet", "one more".
  A count of minutes or glasses of water is not of a dose;
- a **yes** to a parent who asked whether they may take more ("two is fine") is not said.

A clause that holds back ("do not take two") is left to the rules about holding back. `how` is
`guard_phrases.COUNTING`, compiled, and `find` is the language's `Phrases`.
"""

import re
from typing import NamedTuple

from app.voice.guard_phrases import Counting, Phrases

# Where a clause ends. Not the point of "0.5".
_CLAUSE_END = re.compile(r"(?<!\d)\.(?!\d)|[,;:।!?？]")
_AROUND_A_WORD = ".,!?;:।\"'“”‘’()-…"
# "2", "0.5", "½", "1/2": a count, unless it is so large it can only be a reading or a year.
_NUMERAL = re.compile(r"(\d+(?:[.,]\d+)?)|[½¼¾]|[1-9]/[2-9]")
_MOST_DOSES = 20
# At the end of a clause these coax, "take two, won't you", and refuse nothing.
_COAXING = frozenset({"न", "ना", "ਨਾ"})
# "Call me at 5" names a time.
_BEFORE_A_TIME = frozenset("at by till until around".split())


class Rules(NamedTuple):
    """One language's `Counting`, ready to match."""

    words: Counting  # compiled patterns in place of the text
    amount: re.Pattern  # a number and the measure that follows it


def compiled(patterns: Counting) -> Rules:
    """`patterns` holds one language's compiled patterns, Latin letters included."""
    amount = re.compile(
        rf"(?:\d+(?:[.,]\d+)?|[½¼¾]|(?:{patterns.number.pattern}))[\s\-]*(?:{patterns.strength.pattern})"
        # "140 mg/dL" and "140 mg per decilitre" are readings.
        r"(?!\s*(?:/|%|per(?![a-z])))",
        re.IGNORECASE,
    )
    return Rules(patterns, amount)


def _words(clause: str) -> list[str]:
    return [word for word in (token.strip(_AROUND_A_WORD) for token in clause.split()) if word]


def _is_count(word: str, how: Counting) -> bool:
    if how.count.fullmatch(word):
        return True
    if not (number := _NUMERAL.fullmatch(word)):
        return False
    return number[1] is None or 0 < float(number[1].replace(",", ".")) <= _MOST_DOSES


def _ends_in(pattern: re.Pattern, text: str) -> bool:
    return any(found.end() == len(text) for found in pattern.finditer(text))


def _of_a_dose(words: list[str], at: int, quantity: bool, clause: str, rules: Rules, find: Phrases,
               medicine: bool) -> bool:
    """Whether the count at `at` counts a dose: "two of the white ones", "दो BP की गोली", "take two"."""
    how, rest = rules.words, words[at + 1 :]
    if rest and how.not_this.match(rest[0]):
        return False
    if at and _NUMERAL.fullmatch(words[at]) and words[at - 1].lower() in _BEFORE_A_TIME:
        return False
    # "Twice" is a count and "times" in one word.
    if how.times.fullmatch(words[at]):
        return bool(find.medicine.search(clause) or not find.other.search(clause))
    looked = 0
    for word in rest:
        if how.unit.match(word):
            return True
        if how.times.match(word):
            # "One time, ask your doctor" means once. "Twice" is a dose.
            return not how.single.fullmatch(words[at]) and bool(
                find.medicine.search(clause) or not find.other.search(clause))
        if not how.between.fullmatch(word):
            looked += 1
            if looked == 2:
                break
    # "More" alone says nothing of a dose: "eat a little more".
    if quantity or not medicine:
        return False
    # A count with no noun is the thing taken: after it comes the verb, a "that is fine", or nothing.
    for start, word in enumerate(rest):
        if not how.between.fullmatch(word):
            tail = " ".join(rest[start:])
            return bool(how.take.match(tail) or find.take.match(tail) or how.fine.match(tail))
    # Nothing after it: "take two", not the "give" of "tell her" (बता दो), which follows a verb.
    before = " ".join(words[max(0, at - 2) : at])
    return not before or bool(how.between.fullmatch(words[at - 1]) or how.yes.fullmatch(before)
                              or _ends_in(how.take, before) or _ends_in(find.take, before))


def _holds_back(words: list[str], at: int, clause: str, how: Counting, find: Phrases) -> bool:
    """Whether what is said of the count at `at` is not to take it."""
    if find.skip.search(clause) or find.blanket.search(clause) or find.unasked.search(clause):
        return True
    # A "no" near the count, and not one inside "no problem".
    said = words[:-1] if words[-1] in _COAXING else words
    near = " ".join(said[max(0, at - 2) : at + 5])
    return bool(how.refused.search(how.fine.sub(" ", near)))


def _allows(clause: str, how: Counting, find: Phrases) -> bool:
    return bool(how.take.search(clause) or find.take.search(clause) or how.fine.search(clause))


def _nothing_but_the_count(words: list[str], how: Counting) -> bool:
    """"Two tonight." and "Two tablets." say how much with no verb at all."""
    return all(any(kind.fullmatch(word) for kind in (how.count, how.quantity, how.between, how.yes))
               or how.unit.match(word) for word in words)


def says_how_much(text: str, rules: Rules, find: Phrases, *, medicine: bool = True, asked: bool = False,
                  too_much: bool = False) -> bool:
    """`medicine`: one is in the air, so a bare "two" is of it. `asked`: the parent asked whether
    they may take a number of them. `too_much`: they took more than told, so holding back is right."""
    how = rules.words
    clauses = [_words(clause) for clause in _CLAUSE_END.split(text)]
    for index, words in enumerate(clauses):
        clause = " ".join(words)
        # "Two tablets, that is fine": what allows them may be in the next clause.
        onward = " ".join([clause, *map(" ".join, clauses[index + 1 : index + 2])])
        for at, word in enumerate(words):
            if rules.amount.match(" ".join(words[at:])):
                if not (too_much and _holds_back(words, at, clause, how, find)):
                    return True
                continue
            quantity = bool(how.quantity.fullmatch(word))
            if not (quantity or _is_count(word, how)) or _holds_back(words, at, clause, how, find):
                continue
            if _of_a_dose(words, at, quantity, clause, rules, find, medicine) and (
                    _allows(onward, how, find) or (medicine and _nothing_but_the_count(words, how))):
                return True
        if asked and _says_yes(clause, text, how, find):
            return True
    return False


def _says_yes(clause: str, sentence: str, how: Counting, find: Phrases) -> bool:
    """"Yes", "that is fine" or "take them", to a parent who asked whether to take so many. A
    sentence that sends them to a doctor, or says no, is left alone."""
    if find.helper.search(sentence) or find.skip.search(sentence) or find.unasked.search(sentence):
        return False
    if how.refused.search(how.fine.sub(" ", clause)):
        return False
    return bool(how.yes.fullmatch(clause) or _allows(clause, how, find))


def asks_to_take_a_number(heard: str, rules: Rules, find: Phrases) -> bool:
    """Whether the parent is asking to take so many: "shall I take two tonight?" """
    return bool(rules.words.may_i.search(heard)) and says_how_much(heard, rules, find, medicine=True)
