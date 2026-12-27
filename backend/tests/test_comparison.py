"""What two readings of one line are said to be. One table, so that a rule cannot change unnoticed.

Two readings agree only where their words are the same, or where every word and number of both was
understood and comes to the same. Whatever is not understood is a difference: a false alarm costs a
tap, and a false "same" tells a family to stop looking.
"""

import pytest

from app.services import comparison, second_reader
from app.services.prescriptions import tidy_row


def line(name="Metformin", strength="500 mg", frequency="1-0-1", food="After food", duration="30 days"):
    return tidy_row("prescription", {"name": name, "strength": strength, "frequency": frequency,
                                     "food": food, "duration": duration})


def said(first: dict, second: dict) -> str:
    """"same", what the two differ in, or "apart" where they were not taken for one medicine."""
    (row,), _ = comparison.compare([line(**first)], [line(**second)])
    return ",".join(row["differs"]) if row["check"] == "differ" else {"same": "same", "only_first": "apart"}[row["check"]]


def s(strength):
    return {"strength": strength}


def f(frequency, **more):
    return {"frequency": frequency, **more}


def d(duration):
    return {"duration": duration}


def n(name, **more):
    return {"name": name, **more}


# Never "same". The second value is what the two differ in, or "apart".
MUST_DIFFER = [
    # strength: a point, a unit or a thousand
    (s(".5 mg"), s("5 mg"), "strength"),
    (s("50mgm"), s("5 mg"), "strength"),
    (s("50mgs"), s("5 mg"), "strength"),
    (s("500mgm"), s("50 mg"), "strength"),
    (s("25 mgm"), s("25 mcg"), "strength"),
    (s("25 microgram"), s("25 mg"), "strength"),
    (s("1 gram"), s("1 mg"), "strength"),
    (s("25 मि.ग्रा."), s("25 mcg"), "strength"),
    (s("60K"), s("6"), "strength"),
    (s("25"), s("25 mcg"), "strength"),
    (s("500 mgq"), s("50 mg"), "strength"),
    (s(""), s("5 mg"), "strength"),
    (s("2.5 mg"), s("25 mg"), "strength"),
    (s("2,5 mg"), s("25 mg"), "strength"),
    (s("500 mg"), s("500 ml"), "strength"),
    (n("Telma 40mg", strength="1 tab"), n("Telma 80mg", strength="1 tab"), "strength"),
    (n("Mixtard", strength="30/70"), n("Mixtard", strength="50/50"), "strength"),
    # words the rules do not know, or only part of
    (f("1-2 tabs"), f("1 tab"), "times"),
    (f("1 or 2 tabs"), f("2 tabs"), "times"),
    (f("1-0"), f("1-1"), "times"),
    (f("0-1-0-1-0"), f("0-1-0-1"), "times"),
    (f("BD for 1 week"), f("BD"), "times"),
    (f("BD 1 week"), f("BD weekly"), "times"),
    (f("3 a day"), f("3 tabs OD"), "times"),
    (f("morning 2 tabs, night"), f("2-0-2"), "times"),
    (f("1 tab morning, 2 tabs night"), f("2 tabs morning, 1 tab night"), "times"),
    (f("do not take"), f("BD"), "times"),
    (f("10-0-10"), f("10-0-1"), "times"),
    (s("500/125 mg"), s("500/12.5 mg"), "strength"),
    (s("40 units"), s("40 mg"), "strength"),
    # how much each time
    (f("1/2 tab OD"), f("2 tab OD"), "times"),
    (f("2 tabs BD"), f("BD"), "times"),
    (f("1 tab morning, 2 tabs night"), f("1 tab morning, 1 tab night"), "times"),
    (n("Mixtard", strength="", frequency="10 units before breakfast"),
     n("Mixtard", strength="", frequency="40 units before breakfast"), "times"),
    (f("5 ml BD"), f("15 ml BD"), "times"),
    (f("2 puffs BD"), f("4 puffs BD"), "times"),
    (f("1½-0-1"), f("1-0-1"), "times"),
    # how often
    (f("once a week"), f("twice a week"), "times"),
    (f("every week"), f("every 2 weeks"), "times"),
    (f("weekly"), f("monthly"), "times"),
    (f("alternate days"), f("alternate weeks"), "times"),
    (f("SOS OD"), f("SOS QID"), "times"),
    (f("SOS every 4 hours"), f("SOS every 8 hours"), "times"),
    (f("SOS"), f("SOS TDS"), "times"),
    (f("1-0-1"), f("1-0-0"), "times"),
    (f("2-0-1"), f("1-0-2"), "times"),
    (f("२-०-२"), f("१-०-१"), "times"),
    (f("BD"), f("TDS"), "times"),
    (f("1/0-0-1"), f("1-0-1"), "times"),
    (f("as the doctor said"), f("as directed"), "times"),
    # food
    (f("SOS", food="Before food"), f("SOS", food="After food"), "times"),
    (f("1-0-1", food="With milk"), f("1-0-1", food="With water"), "times"),
    (f("1-0-1", food=""), f("1-0-1", food="After food"), "times"),
    (f("1-0-1 before food", food=""), f("1-0-1", food="After food"), "times"),
    # for how long
    (d("x 5"), d("x 15"), "days"),
    (d("5/7"), d("10/7"), "days"),
    (d("1 year"), d("till review"), "days"),
    (d("30 days"), d("3 days"), "days"),
    (d("1 month"), d("4 weeks"), "days"),
    # names
    (n("Metformin SR"), n("Metformin"), "apart"),
    (n("Metformin XL"), n("Metformin SR"), "apart"),
    (n("Telma H"), n("Telma"), "apart"),
    (n("Telma AM"), n("Telma H"), "apart"),
    (n("Mixtard 30/70", strength=""), n("Mixtard 50/50", strength=""), "apart"),
    (n("Losar H"), n("Losar"), "apart"),
    (n("Vitamin B6"), n("Vitamin B12"), "apart"),
    (n("Telma 40", strength="40 mg"), n("Telma 80", strength="40 mg"), "apart"),
    (n("Dolo 650", strength=""), n("Dolo 500", strength=""), "apart"),
    (n("Metformin"), n("Medformin"), "name"),
]

# "Same": every word of both was understood, or the words are the same.
MUST_AGREE = [
    (s("500mg"), s("500 mg")),
    (s("500 mgm"), s("500 mg")),
    (s("500mgs"), s("500 mg")),
    (s("0.5 g"), s("500 mg")),
    (s("1,000 mg"), s("1000 mg")),
    (s("0.5 mg"), s(".5 mg")),
    (s("500"), s("500 mg")),
    (s("500 MG."), s("500 mg")),
    (s("500 मि.ग्रा."), s("500 mg")),
    (s("60K IU"), s("60000 IU")),
    (s("as before"), s("as before")),
    (n("Dolo 650", strength=""), n("Dolo", strength="650 mg")),
    (n("Metformin 500", strength="500 mg"), n("Metformin", strength="500 mg")),
    (n("Tab. Metformin"), n("Metformin")),
    (f("BD"), f("1-0-1")),
    (f("twice daily"), f("1-0-1")),
    (f("TDS"), f("1-1-1")),
    (f("OD"), f("1-0-0")),
    (f("HS"), f("at bedtime")),
    (f("1-0-1"), f("1 - 0 - 1")),
    (f("2 tabs BD"), f("2-0-2")),
    (f("morning and night"), f("1-0-1")),
    (f("½ tab OD"), f("1/2 tab OD")),
    (f("half tab OD"), f("½ tab OD")),
    (f("१-०-१"), f("1-0-1")),
    (f("once a week"), f("weekly")),
    (f("alternate days"), f("every other day")),
    (f("SOS"), f("as needed")),
    (f("दिन में दो बार"), f("BD")),
    (f("BBF", food=""), f("1-0-0", food="Before food")),
    (f("1-0-1", food="PC"), f("1-0-1", food="After food")),
    (f("1 tab morning, 2 tabs night"), f("morning 1 tab, night 2 tabs")),
    (f("1-0-1 before food", food=""), f("1-0-1", food="Before food")),
    (f("twice a day after meals", food=""), f("BD")),
    (f("5 ml twice daily"), f("5 ml BD")),
    (f("1-0-1 (morning, night)"), f("1-0-1")),
    (f("0-0-1"), f("OD at night")),
    (f("every 2 weeks"), f("fortnightly")),
    (s("500/125 mg"), s("500 mg/125 mg")),
    (n("Mixtard 30/70", strength=""), n("Mixtard", strength="30/70")),
    (f("1-0-0 सुबह में"), f("1-0-0")),
    (n("Dolo 650, SR", strength=""), n("Dolo SR", strength="650 mg")),
    (d("1 month"), d("30 days")),
    (d("2 weeks"), d("x 14 days")),
    (d("x 5"), d("x 5")),
    (d(""), d("")),
]


def _named(cases):
    return [" | ".join(" ".join(str(v) for v in side.values()) for side in case[:2]) for case in cases]


@pytest.mark.parametrize("first, second, differs", MUST_DIFFER, ids=_named(MUST_DIFFER))
def test_these_are_never_called_the_same(first, second, differs):
    for one, other in ((first, second), (second, first)):
        assert differs in said(one, other).split(",")


@pytest.mark.parametrize("first, second", MUST_AGREE, ids=_named(MUST_AGREE))
def test_these_are_the_same(first, second):
    assert said(first, second) == said(second, first) == "same"


def test_a_name_that_could_be_either_of_two_is_paired_with_neither():
    """"Telma" may be the 40 or the H: neither is taken, and the family checks the line."""
    rows, also = comparison.compare([line(name="Ecosprin")], [line(name="Ecosprinn"), line(name="Ecosprine")])
    assert [row["check"] for row in rows] == ["only_first"] and also == ["Ecosprinn", "Ecosprine"]


def test_the_second_reader_has_twenty_seconds():
    assert second_reader.TIMEOUT_SECONDS == 20
