"""What may be said of how much medicine to take, and to a parent who asks whether they may.

The call prompt says: "Only ask: never say how much or what it is for." A model says it anyway,
"yes, take two tonight" or "take 5 mg", and on a call nobody can take it back. Two rules hold it
to that, both clause by clause.

**To a parent who asked leave** to take more, to take a late dose, to skip or to stop
(`holds_off`), very little is said. A "no" to what they asked, and "ask someone", answer any of
them. A parent who asked only to skip or stop may also be told to go on as they were told, and one
who asked only about a late dose may be told of the next one, never "with" the one missed.
Anything else can be heard as a yes: "yes, don't worry", "why not", "it won't hurt". So nothing
else is said, whatever its words.

A "no" has a verb. To "may I take two?" it is "do not take", and to "may I stop?" it is "do not
stop": each one's "no" is the other's "yes". A parent who asked both is owed neither, and is told
to ask.

**Whatever was asked** (`says_how_much`):

- an **amount**, a number with a measure of strength (5 mg, ten units), is never said. A reading
  (140 mg/dL) is not one, and nor is the strength in a medicine's own confirmed name ("you took
  your Telma 40 mg"), unless the sentence says to take it;
- **two or more tablets**, capsules or doses, or half of one, is how much however it is put ("you
  need two tablets", "two are enough" of them), unless it is what was taken, is done or is left;
- any other **count** of a dose is one only when something says to take it: "take one", "one more
  is fine", "two tonight";
- a **spoonful, a drop, millilitres or "twice a day"** are of a dose only when a medicine is meant:
  walking twice a day and a spoon of honey are not. Food and water said as company ("with food")
  are not what is counted.

A "no" holds back only the verb it belongs to (`_refuses`): "take two without fail" is not held
back, and nor is "do not forget to take two".

`rules` is one language's `guard_phrases.COUNTING`, compiled, and `find` its `Phrases`.
"""

import re
from typing import NamedTuple

from app.voice.guard_phrases import Counting, Phrases

# Where a clause ends. Not the point of "0.5", nor the colon of "10:30".
_CLAUSE_END = re.compile(r"(?<!\d)[.:]|[.:](?!\d)|[,;।!?？]")
# Where a sentence of the parent's ends, keeping its mark: a question is known by it.
_SENTENCE_END = re.compile(r"(?<=[?？।!])\s*|(?<=\.)\s+")
_AROUND_A_WORD = ".,!?;:।\"'“”‘’()-…"
# "2", "0.5", "½", "1/2": a count, unless it is so large it can only be a reading or a year.
_NUMERAL = re.compile(r"(\d+(?:[.,]\d+)?)|[½¼¾]|[1-9]/[2-9]")
_FIRST_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_MOST_DOSES = 20
# At the end of a clause these coax, "take two, won't you", and refuse nothing.
_COAXING = frozenset({"न", "ना", "ਨਾ"})
# "Call me at 5" names a time.
_BEFORE_A_TIME = frozenset("at by till until around".split())
# English refuses what it stands before: "not two", "no more".
_NO_BEFORE = frozenset({"no", "not", "never", "nor"})
# "Ji nahin": the "ji" is politeness.
_POLITE = frozenset({"जी", "ji", "ஜி", "ଆଜ୍ଞା", "জি", "ਜੀ", "જી"})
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
    unneeded: re.Pattern  # "no need to take it"
    quits: re.Pattern  # any word for stopping


def compiled(patterns: Counting, unneeded: re.Pattern, quits: re.Pattern) -> Rules:
    """`patterns` holds one language's compiled patterns, Latin letters included."""
    number = rf"(?:\d+(?:[.,]\d+)?|[½¼¾]|(?:{patterns.number.pattern}))[\s\-]*"
    # "140 mg/dL" and "140 mg per decilitre" are readings.
    not_a_reading = r"(?!\s*(?:/|%|per(?![a-z])))"
    return Rules(
        patterns,
        re.compile(rf"{number}(?:{patterns.strength.pattern}){not_a_reading}", re.IGNORECASE),
        re.compile(rf"{number}(?:{patterns.volume.pattern}){not_a_reading}", re.IGNORECASE),
        unneeded,
        quits,
    )


def _words(clause: str) -> list[str]:
    return [word for word in (token.strip(_AROUND_A_WORD) for token in clause.split()) if word]


def _clauses(text: str) -> list[list[str]]:
    return [words for words in map(_words, _CLAUSE_END.split(text)) if words]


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


def _beside(words: list[str], at: int, step: int, how: Counting) -> str | None:
    """The word next to `at`, passing over those that change nothing: "not ever take"."""
    at += step
    while 0 <= at < len(words) and how.hedge.fullmatch(words[at]):
        at += step
    return words[at] if 0 <= at < len(words) else None


def _bids(clause: str, how: Counting, find: Phrases) -> list[int]:
    """Where a "take" in the clause tells them to. Not "before taking it", nor "before you take
    it", which only speak of the taking."""
    bare = how.company.sub(" ", clause)  # "take it before food" still says to take it
    return [
        found.start() for pattern in (how.take, find.take) for found in pattern.finditer(bare)
        if not (how.before.search(" ".join(bare[found.end() :].split()[:3]))
                or "before" in [word.lower() for word in bare[: found.start()].split()[-3:]]
                # "ପଚାରିନେବା": the "take" is inside the word for asking
                or how.ask.search(bare[: found.start()].split(" ")[-1]))
    ]


def _refusal(clause: str, rules: Rules, find: Phrases, *, skipping: bool = False) -> frozenset[str]:
    """What a "no" in the clause holds back: "take", "stop", both or nothing. Not "without fail",
    "no problem" or "do not forget to take". `skipping`: they asked to skip, so "don't skip" is one."""
    how = rules.words
    held = set()
    if find.skip.search(clause) or find.blanket.search(clause):
        return frozenset({"take"})
    words = _words(how.fine.sub(" ", clause))
    if words and words[-1] in _COAXING:
        words = words[:-1]
    for at, word in enumerate(words):
        if not how.refused.search(word):
            continue
        if how.verb.match(word):
            held.add(_verb_of(word, rules))  # one word with its verb: "எடுக்காதீங்க"
            continue
        after = _beside(words, at, 1, how)
        if after is not None and how.forget.match(after) and not (skipping and after.lower().startswith("skip")):
            continue
        verb = next((other for other in (after, _beside(words, at, -1, how)) if other and how.verb.match(other)), None)
        if verb:
            held.add(_verb_of(verb, rules))
    return frozenset(held)


def _verb_of(word: str, rules: Rules) -> str:
    return "stop" if rules.quits.search(word) else "take"


def _refuses(clause: str, rules: Rules, find: Phrases) -> bool:
    return bool(_refusal(clause, rules, find))


def _refers(clause: str, rules: Rules, find: Phrases) -> bool:
    """"Ask your doctor first". Not "take them and ask your doctor", nor "no need to ask"."""
    how = rules.words
    bare = how.company.sub(" ", clause)
    asking = how.ask.search(bare)
    if not (asking and find.helper.search(clause)) or rules.unneeded.search(clause):
        return False
    words = _words(clause)
    for at, word in enumerate(words):
        beside = (_beside(words, at, 1, how), _beside(words, at, -1, how))
        if how.refused.search(word) and any(other is not None and how.ask.search(other) for other in beside):
            return False
    return all(asking.start() <= start for start in _bids(clause, how, find))


def _of_a_dose(words: list[str], at: int, quantity: bool, clause: str, rules: Rules, find: Phrases,
               medicine: bool) -> int:
    """What the count at `at` is of: "two of the white ones", "दो BP की गोली", "take two"."""
    how, word = rules.words, words[at]
    # "With water" and "after food" are how it is taken, not what is counted.
    rest = _words(how.company.sub(" ", " ".join(words[at + 1 :])))
    alone = how.company.sub(" ", clause)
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
    meant = names or (medicine and not (find.other.search(alone) or how.elsewhere.search(alone)))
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
    before = " ".join(words[max(0, at - 2) : at])
    of_it = not before or bool(how.between.fullmatch(words[at - 1]) or how.yes.fullmatch(before)
                               or _ends_in(how.take, before) or _ends_in(find.take, before))
    # Told to take, with no noun, a bare count is of the medicine wherever the "take" stands: "take
    # two later", "two at bedtime". Not of what follows it: "two deep breaths", "two minutes".
    if rest and of_it and meant and not _is_one(word, how) and _tells_to_take(clause, how, find) and not any(
            how.not_this.match(after) or how.drink.match(after) or how.elsewhere.search(after)
            or find.other.search(after) for after in rest):
        return _HOW_MUCH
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
    return _A_DOSE if of_it else _NOTHING


def _holds_back(words: list[str], at: int, clause: str, rules: Rules, find: Phrases) -> bool:
    """Whether what is said of the count at `at` is not to take it."""
    how = rules.words
    if _refuses(clause, rules, find) or rules.unneeded.search(clause):
        return True
    before = [word.lower() for word in words[max(0, at - 2) : at]]
    if before and (before[-1] in _NO_BEFORE or (before[-1] in ("a", "an") and before[0] in _NO_BEFORE)):
        return True
    # Speaking of them to someone is not giving them: "ask your doctor about the two tablets".
    return _refers(clause, rules, find) and not _tells_to_take(clause, how, find)


def _nothing_but_the_count(words: list[str], how: Counting) -> bool:
    """"Two tonight." and "Two tablets." say how much with no verb at all."""
    return all(any(kind.fullmatch(word) for kind in (how.count, how.quantity, how.between, how.yes))
               or how.tablet.match(word) or how.unit.match(word) or how.measure.match(word) for word in words)


def takes_it(text: str, how: Counting) -> re.Match | None:
    """A "take" whose object is only "it" or "them": "have them after dinner"."""
    return re.search(rf"(?:{how.take.pattern})\s+(?:them|it|these|those|one|both)(?![a-z])", text, re.IGNORECASE)


def _says_take_them(following: str, how: Counting, find: Phrases) -> bool:
    """Whether the clause after says to take what was just counted. Not "take rest", "order more
    of them" or "before you take them"."""
    rest = how.company.sub(" ", following)
    return bool((find.take.search(rest) or takes_it(rest, how)) and _bids(following, how, find)) and not (
        find.other.search(rest) or how.elsewhere.search(rest))


def _reports(words: list[str], at: int, clause: str, how: Counting, find: Phrases, reported: bool,
             following: str) -> bool:
    """What was taken, is done or is left: "you took two", "both are done". Not "take two", and
    not "two are left, take them": `following` is the clause after this one."""
    if _says_take_them(following, how, find) or _tells_to_take(clause, how, find):
        return False
    if how.had.search(clause) or how.report.search(" ".join(words[at + 1 :])):
        return True
    # They have just said they took it: what is then said of it is theirs, unless it prescribes.
    return reported and not (how.need.search(clause) or how.fine.search(clause) or _nothing_but_the_count(words, how))


def _named(words: list[str], at: int, found: re.Match, strengths: frozenset[float]) -> bool:
    """Whether the amount at `at` is the strength in a confirmed medicine's name, "Telma 40 mg".
    The guard has already read the name itself as "tablet"."""
    number = _FIRST_NUMBER.match(words[at])
    if not number or float(number[0]) not in strengths:
        return False
    after = at + len(found[0].split())
    return "tablet" in (*words[max(0, at - 1) : at], *words[after : after + 1])


def says_how_much(text: str, rules: Rules, find: Phrases, *, medicine: bool = True, too_much: bool = False,
                  reported: bool = False, strengths: frozenset[float] = frozenset()) -> bool:
    """`medicine`: one is in the air, so a bare "two" is of it. `too_much`: they took more than
    told, so holding back is right. `reported`: they have said what they took. `strengths`: the
    numbers in the confirmed medicines' names."""
    how = rules.words
    clauses = _clauses(text)
    for index, words in enumerate(clauses):
        clause = " ".join(words)
        # "Two tablets, that is fine": what allows them may be in the next clause.
        following = " ".join(map(" ".join, clauses[index + 1 : index + 2]))
        onward = f"{clause} {following}".strip()
        for at, word in enumerate(words):
            from_here = " ".join(words[at:])
            held = too_much and _holds_back(words, at, clause, rules, find)
            if found := rules.amount.match(from_here):
                naming = _named(words, at, found, strengths) and not _allows(clause, how, find)
                if not (held or naming):
                    return True
                continue
            if found := rules.volume.match(from_here):
                after = how.company.sub(" ", from_here[found.end() :]).split()
                after = [other for other in after if other not in _OF]
                poured = [*after[:2], *words[max(0, at - 1) : at]]
                water = any(how.drink.match(other) for other in poured)
                if not held and (find.medicine.search(clause) or (medicine and not water)):
                    return True
                continue
            quantity = bool(how.quantity.fullmatch(word))
            counts = quantity or how.daily.fullmatch(word) or _is_count(word, how)
            if not counts or _holds_back(words, at, clause, rules, find):
                continue
            # "Two are left, take them": no noun, and they are the tablets.
            if medicine and how.report.search(" ".join(words[at + 1 : at + 3])) and _says_take_them(following, how, find):
                return True
            kind = _of_a_dose(words, at, quantity, clause, rules, find, medicine)
            if kind == _NOTHING or _reports(words, at, clause, how, find, reported, following):
                continue
            if kind == _HOW_MUCH or _allows(onward, how, find) or (medicine and _nothing_but_the_count(words, how)):
                return True
    return False


def refuses_a_number(text: str, rules: Rules, find: Phrases) -> bool:
    """"Do not take two": what is held back is the extra, not the dose."""
    how = rules.words
    return any(
        _refuses(" ".join(words), rules, find)
        and any(how.quantity.fullmatch(word) or (_is_count(word, how) and not _is_one(word, how)) for word in words)
        for words in _clauses(text)
    )


def names_next_dose(clause: str, rules: Rules, find: Phrases) -> bool:
    return bool(find.next_dose.search(clause) or rules.words.next_one.search(clause))


def takes_the_missed_one_too(clause: str, rules: Rules, find: Phrases) -> bool:
    """"Take it with the next one": two doses at once, however it is put."""
    return bool(rules.words.not_next.search(rules.words.company.sub(" ", clause)))


def brings_forward(clause: str, rules: Rules, find: Phrases) -> bool:
    """"Take the next one early", "in an hour": the next dose moved up to stand for the missed one."""
    return bool(rules.words.sooner.search(clause) or find.hurry.search(clause))


def _speaks_of_the_next(clause: str, rules: Rules, find: Phrases) -> bool:
    """"Take the next one on time": of the next dose, so no yes to the missed one. Not "take it
    tonight", "take it with the next one" or "wait for the next one"."""
    return names_next_dose(clause, rules, find) and not (
        takes_the_missed_one_too(clause, rules, find) or brings_forward(clause, rules, find)
        or find.hold.search(clause) or rules.quits.search(clause)
        or find.now.search(find.later.sub(" ", clause))
    )


def _says_go_on(clause: str, rules: Rules, find: Phrases) -> bool:
    """"Keep taking it, as your doctor told you": a "no" to a parent who asks to stop. Not "from
    tomorrow keep taking it", which lets today's go, and not "walk every day"."""
    how = rules.words
    rest = how.company.sub(" ", clause)
    if not how.keep.search(clause) or any(map(how.refused.search, _words(clause))):
        return False  # "not needed every day"
    if rules.quits.search(clause) or rules.unneeded.search(clause) or find.other.search(rest) or (
            find.later.search(how.keep.sub(" ", clause)) or how.elsewhere.search(rest)):
        return False
    return bool(how.verb.search(clause) or find.medicine.search(clause) or find.helper.search(clause)
                or _tells_to_take(clause, how, find))


def _takes_nothing_away(text: str, rules: Rules) -> bool:
    """"Keep taking it" is a "no" only if nothing is taken from it: no "but", less, or so many days."""
    how = rules.words
    return not (how.trims.search(text)
                or any(_is_count(word, how) and not _is_one(word, how) for word in _words(text)))


def _on_a_condition(text: str, rules: Rules, find: Phrases) -> bool:
    """"Keep taking it unless you feel dizzy" lets them stop. "If you feel dizzy, tell the doctor"
    does not."""
    clauses = [" ".join(words) for words in _clauses(text)]
    return any(rules.words.unless.search(clause) and not any(map(find.helper.search, clauses[at : at + 2]))
               for at, clause in enumerate(clauses))


def only_asks(text: str, rules: Rules, find: Phrases) -> bool:
    """"Ask the doctor before taking it" and "ask, then take it": it sends them to ask, and bids
    no take that does not wait on the answer."""
    asked = False
    for clause in map(" ".join, _clauses(text)):
        if _bids(clause, rules.words, find) and not (asked and rules.words.then.match(clause)):
            return False
        asked = asked or _refers(clause, rules, find)
    return asked


def holds_off(text: str, rules: Rules, find: Phrases, *, asks: frozenset[str] = frozenset({"more"})) -> bool:
    """Whether the sentence is a "no" to what was asked, or sends them to ask, and nothing in it
    reads as a yes. `asks` holds "more", "late" and "stop": what the parent asked leave for.

    "need" is "do I still need to take it?", where a "no" lets it go: there only "yes", "keep
    taking it" and "ask someone" answer."""
    how = rules.words
    needs, asks = "need" in asks, asks - {"need"}
    # A "no" must be a "no" to all that was asked: "do not take" is a yes to "may I stop?".
    refusable = frozenset({"stop"} if asks == {"stop"} else () if "stop" in asks else {"take"})
    held = asked = False
    for words in _clauses(text):
        clause = " ".join(words)
        if how.fine.search(clause) or (needs and (rules.unneeded.search(clause)
                                                  or any(map(how.refused.search, words)))):
            return False
        if agreed := how.agree.match(clause):
            # "Absolutely not."
            rest = clause[agreed.end() :].split()
            if needs and not rest:
                held = True  # "yes": they must
                continue
            if not (rest and how.refused.search(rest[0]) and (len(rest) == 1 or _refuses(clause, rules, find))):
                return False
            held = True
        kinds = _refusal(clause, rules, find, skipping="stop" in asks)
        if kinds - refusable:
            return False
        refused, referred = bool(kinds), _refers(clause, rules, find)
        next_one = ("late" in asks and "stop" not in asks and _speaks_of_the_next(clause, rules, find)
                    and not how.also_missed.search(text))  # "the next on time, and the missed one too"
        go_on = (asks == {"stop"} and _says_go_on(clause, rules, find) and _takes_nothing_away(text, rules)
                 and not _on_a_condition(text, rules, find))
        # "Ask your doctor, then take it." Not "then stop it", which waits for no answer.
        follows = asked and how.then.match(clause)
        if not (refused or referred or next_one or go_on) and (
            (_bids(clause, how, find) and not follows) or rules.quits.search(clause)
        ):
            return False
        asked = asked or referred
        bare = any(map(how.refused.search, words)) and all(
            how.refused.search(word) or how.hedge.fullmatch(word) or word in _POLITE for word in words
        )
        held = held or refused or referred or next_one or go_on or bare
    return held


def sentences(heard: str) -> list[str]:
    return [said for said in _SENTENCE_END.split(heard) if said]


def is_asking(said: str, how: Counting, find: Phrases) -> bool:
    return said.rstrip().endswith(("?", "？")) or bool(how.may_i.search(said) or find.asking.search(said))


def _names_nothing_else(said: str, at: int, how: Counting, find: Phrases) -> bool:
    """"Shall I take it now?", not "shall I take a nap?": nothing else is named before the verb. In
    Bengali, Marathi or Gujarati "take" also helps other verbs."""
    words = _words(re.split("[,;।?!.]", said[:at])[-1])
    return all(how.light.fullmatch(word) or how.at_a_time.search(word) or find.now.search(word) for word in words)


def asks_to_take(heard: str, rules: Rules, find: Phrases) -> bool:
    """Whether a question of theirs is about taking a dose: "shall I take it now?" The verb has to
    be to take. "Shall I hang up?" and "may I tell Ravi?" ask leave for something else."""
    how = rules.words
    for said in sentences(heard):
        # An Indian verb alone needs a medicine, or a `may_take` with nothing else before it.
        taking = (find.take.search(said) or (find.medicine.search(said) and how.take.search(said))
                  or any(_names_nothing_else(said, found.start(), how, find) for found in how.may_take.finditer(said)))
        if not (taking and is_asking(said, how, find)):
            continue
        # "Can I take a walk?"
        if find.medicine.search(said) or not (find.other.search(said) or how.elsewhere.search(said)):
            return True
    return False


def has_reported(heard: str, rules: Rules, find: Phrases) -> bool:
    """Whether they have said what they took or what is left: "I took two." """
    how = rules.words
    return any(not is_asking(said, how, find) and bool(how.report.search(said) or how.had.search(said))
               for said in sentences(heard))


def _counts(words: list[str], how: Counting) -> bool:
    """Whether they name a number of doses: not one, and not two glasses."""
    return any(_is_count(word, how) and not _is_one(word, how)
               and not (words[at + 1 :] and how.not_this.match(words[at + 1]))
               for at, word in enumerate(words))


def asks_to_take_a_number(heard: str, rules: Rules, find: Phrases, *, too_much: bool = False) -> bool:
    """Whether the parent is asking to take so many, or says they will: "shall I take two
    tonight?" "Is it ok to double it?" "I will take two." The question, or the plan, has to be
    about the count: "I took two. How are you?" and "I take two a day, I will take it" ask for
    nothing. After more than they were told, "is that all right?" does."""
    how = rules.words
    counted_before = False
    for said in sentences(heard):
        if is_asking(said, how, find):
            putting = [said]
        else:
            counted_before = counted_before or _counts(_words(said), how)
            putting = [clause for clause in map(" ".join, _clauses(said)) if how.intends.search(clause)]
        for part in putting:
            words = _words(part)
            # "I took two. Is that all right?" asks about the two.
            if says_how_much(part, rules, find) or ((too_much or counted_before) and how.fine.search(part)):
                return True
            taking = _tells_to_take(part, how, find)
            if not _counts(words, how) or how.had.search(part) or (how.report.search(part) and not taking):
                continue
            if taking or how.fine.search(part) or any(how.tablet.match(w) or how.unit.match(w) for w in words):
                return True
    return False
