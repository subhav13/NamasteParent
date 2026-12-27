"""Printed instructions into times of day. A wrong one asks about the wrong medicine."""

from datetime import date

import pytest

from app.services.dose_times import AS_NEEDED, NOT_DAILY, SLOTS, UNCLEAR, days, printed_date, timing

AB, AL, AD, BB, BD = "after_breakfast", "after_lunch", "after_dinner", "before_breakfast", "before_dinner"


@pytest.mark.parametrize(
    "frequency, food, slots",
    [
        ("1-0-1", "After food", [AB, AD]),
        ("1-0-0", "Before food", [BB]),
        ("0-0-1", "", [AD]),
        ("0-1-0", "PC", [AL]),
        ("1 - 1 - 1", None, [AB, AL, AD]),
        ("½-0-½", "AC", [BB, BD]),
        ("0.5-0-0.5", "", [AB, AD]),
        ("1+0+1", "", [AB, AD]),
        ("1-0-0-1", "", [AB, "bedtime"]),
        ("OD", "PC", [AB]),
        ("OD (morning)", "After food", [AB]),
        ("OD night", "", [AD]),
        ("once daily at bedtime", "", ["bedtime"]),
        ("HS", "After food", ["bedtime"]),
        ("BD", "AC", [BB, BD]),
        ("B.D.", "", [AB, AD]),
        ("twice daily", "", [AB, AD]),
        ("TDS", "", [AB, AL, AD]),
        ("QID", "", [AB, AL, AD, "bedtime"]),
        ("morning and night", "before food", [BB, BD]),
        ("1 tab in the evening", "", [AD]),
        ("दिन में दो बार", "खाने के बाद", [AB, AD]),
        ("सुबह एक बार", "खाने से पहले", [BB]),
        ("रात को सोने से", "", [AD, "bedtime"]),
    ],
)
def test_times_that_are_understood(frequency, food, slots):
    found = timing(frequency, food)
    assert (found.slots, found.note) == (slots, "")
    assert set(slots) <= set(SLOTS)


@pytest.mark.parametrize(
    "frequency, note",
    [
        ("SOS", AS_NEEDED),
        ("1-0-1 SOS", AS_NEEDED),
        ("when required", AS_NEEDED),
        ("ज़रूरत पड़ने पर", AS_NEEDED),
        ("once a week", NOT_DAILY),
        ("Weekly, Sunday morning", NOT_DAILY),
        ("alternate days", NOT_DAILY),
        ("stat", NOT_DAILY),
        ("every 8 hours", UNCLEAR),
        ("q6h", UNCLEAR),
        ("0-0-0", UNCLEAR),
        ("as directed", UNCLEAR),
        ("5-10-2026", UNCLEAR),
        ("", UNCLEAR),
        (None, UNCLEAR),
    ],
)
def test_what_is_not_a_daily_time_is_left_to_the_family(frequency, note):
    assert (timing(frequency, None).slots, timing(frequency, None).note) == ([], note)


@pytest.mark.parametrize(
    "text, count",
    [("30 days", 30), ("x 5 days", 5), ("2 weeks", 14), ("1 month", 30), ("30 दिन", 30),
     ("0 days", None), ("5000 days", None), ("continue", None), ("", None), (None, None)],
)  # fmt: skip
def test_how_long_a_course_lasts(text, count):
    assert days(text) == count


@pytest.mark.parametrize(
    "text, day",
    [
        ("04/01/2027", date(2027, 1, 4)),
        ("4/1/27", date(2027, 1, 4)),
        ("4-1-2027", date(2027, 1, 4)),
        ("4 Jan 2027", date(2027, 1, 4)),
        ("4th January, 2027", date(2027, 1, 4)),
        ("2027-01-04", date(2027, 1, 4)),
        ("13/13/2027", None),
        ("4 Foo 2027", None),
        ("after 2 weeks", None),
        (None, None),
    ],
)
def test_dates_are_read_day_first(text, day):
    assert printed_date(text) == day


@pytest.mark.parametrize("zero, one", [("०", "१"), ("০", "১"), ("௦", "௧"), ("٠", "١"), ("0", "1")],
                         ids=["Hindi", "Bengali", "Tamil", "Arabic", "Western"])
def test_a_grid_is_read_in_any_script_of_digits(zero, one):
    """The "०" of "१-०-१" is a nil dose, not one due at lunch."""
    assert timing(f"{one}-{zero}-{one}", "").slots == ["after_breakfast", "after_dinner"]
    assert timing(f"{zero}-{zero}-{one}", "").slots == ["after_dinner"]
    assert days(f"{one}{zero} days") == 10
    assert printed_date(f"{one}{zero}/{zero}{one}/2027") == date(2027, 1, 10)
