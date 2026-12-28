"""A dose is a medicine, a meal and a day: what is asked, what is known and what it adds up to."""

import json
import random
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import pytz

from app.schemas import HealthReport
from app.services import call_plan, doses, post_call, summarize
from app.services.metrics_service import medication_score, merge_reports, process_call_report
from app.services.summarize import ExtractedReport
from app.utils.scheduling import metrics_date
from app.voice.agent import _load_parent_context
from app.voice.prompts import build_system_prompt

INDIA = "Asia/Kolkata"
SHARED = json.loads((Path(__file__).parent / "fixtures" / "medicine_agreement.json").read_text())


def at(text):
    return pytz.timezone(INDIA).localize(datetime.fromisoformat(text))


def medicine(title, *slots):
    return {
        "kind": "medicine",
        "title": title,
        "slots": list(slots),
        "starts_on": "2026-01-01",
        "ends_on": None,
    }


def said(name, meal, answer, day=None):
    return {"name": name, "dose": meal, "answer": answer} | ({"day": day} if day else {})


TWO = [medicine("Metformin", "after_breakfast"), medicine("Amlodipine", "after_breakfast")]
PARENT = {"medicines_confirmed": True, "reminders": TWO}


def simulated_responses(answers, when, context):
    """Simulate which agenda items got a reply, independently of the production session."""
    reminders = context.get("reminders") or []
    _, asked = doses.to_call(reminders, when, context.get("doses_asked") or [])
    given = doses._dated_together([dict(a) for a in answers], when, asked, reminders)
    meant = [(a["name"], a["dose"], a["day"]) for a in given if a["answer"] == "took it"]
    return [d for d in asked if (d.name, d.meal, d.day.isoformat()) in meant]


def settled(report: HealthReport, when, context):
    """`call_plan.settle` of a call whose parent said a closed yes to each dose the note has as taken."""
    shown = simulated_responses([a.model_dump() for a in report.medicine_answers], when, context)
    return call_plan.settle(report, when, context, responded=shown)


def note(report: HealthReport):
    return [(a.name, a.dose, a.answer, a.day) for a in report.medicine_answers]


@pytest.mark.parametrize("status", ["unknown", "taken"])
def test_an_unproven_took_it_leaves_no_trace_where_no_medicine_is_confirmed(status):
    claimed = HealthReport(medicine_status=status, medicines_taken=["BP tablet"] if status == "taken" else [],
                           medicine_answers=[said("BP tablet", "breakfast", "took it")])
    report = call_plan.settle(claimed, at("2027-01-04T10:00"), {"reminders": []})
    assert (report.medicine_status, report.medicines_taken, report.medicine_answers) == ("unknown", [], [])
    assert medication_score(report) is None


@pytest.mark.parametrize(
    "heard, names, meant",
    [
        ("Medformin", ["Metformin", "Amlodipine"], "Metformin"),
        ("metformin 500 mg", ["Metformin"], "Metformin"),
        ("Amlodipin", ["Amlodipine 5 mg"], "Amlodipine 5 mg"),
        ("B-12", ["B12"], "B12"),
        # A letter or a number is what tells these apart.
        ("Vitamin B", ["Vitamin D"], "Vitamin B"),
        ("B6", ["B12"], "B6"),
        ("Vitamin D3", ["Vitamin D"], "Vitamin D3"),
        ("Prednisolone", ["Prednisone"], "Prednisolone"),
        ("Iron", ["Zinc"], "Iron"),
        # Two are as close as each other: neither is guessed at.
        ("Metformun", ["Metformin", "Metformon"], "Metformun"),
        ("Metformin", ["Metformin 500 mg", "Metformin 1000 mg"], "Metformin"),
    ],
)
def test_a_name_is_matched_only_when_one_confirmed_medicine_is_meant(heard, names, meant):
    assert doses.confirmed_name(heard, names) == meant


@pytest.mark.parametrize(
    "clock, meal, day",
    [
        # Nothing was asked about it: the latest one that can have been taken.
        ("10:30", "dinner", "2027-01-03"),
        ("19:00", "dinner", "2027-01-04"),
        ("09:00", "breakfast", "2027-01-04"),
        ("10:30", "lunch", "2027-01-03"),
        ("02:00", "bedtime", "2027-01-03"),
        ("02:00", "breakfast", "2027-01-03"),
        ("02:00", "not said", "2027-01-03"),
    ],
)
def test_an_answer_nobody_asked_for_is_dated_from_its_meal_and_the_time(clock, meal, day):
    found = doses.dated(said("Iron", meal, "took it"), at(f"2027-01-04T{clock}"), [], [])
    assert (found["dose"], found["day"]) == (meal, day)


def test_an_answer_is_about_the_newest_dose_the_call_asked_about():
    confirmed = [medicine("Metformin", "after_breakfast", "after_dinner")]
    asked = doses.due(confirmed, at("2027-01-04T09:00"))  # both are yesterday's
    meals = {meal: doses.dated(said("Metformin", meal, "took it"), at("2027-01-04T09:00"), asked,
                               confirmed)
             for meal in ("breakfast", "not said")}  # fmt: skip
    assert (meals["breakfast"]["day"], meals["not said"]["dose"], meals["not said"]["day"]) == (
        "2027-01-03", "dinner", "2027-01-03"
    )  # fmt: skip


def heard(*answers, **more):
    return HealthReport(medicine_answers=list(answers), **more)


def test_one_response_settles_only_that_question():
    report = settled(
        heard(said("Medformin", "breakfast", "took it"), medicine_status="taken"),
        at("2027-01-04T10:30"),
        PARENT,
    )
    assert note(report) == [
        ("Metformin", "breakfast", "not verified", "2027-01-04"),
        ("Amlodipine", "breakfast", "no answer", "2027-01-04"),
    ]
    assert (report.medicine_status, medication_score(report)) == ("unknown", None)
    assert (report.medicines_taken, report.medicines_pending) == ([], [])


@pytest.mark.parametrize(
    "live_tool, status",
    [("taken", "unknown"), ("unknown", "unknown"), ("missed", "missed"), ("pending", "pending")],
)
def test_a_word_about_no_dose_in_particular_cannot_say_taken(live_tool, status):
    """The live tool reports "medicines" without saying which: a miss is kept, a "taken" is not."""
    report = call_plan.settle(
        HealthReport(medicine_status=live_tool), at("2027-01-04T10:30"), PARENT
    )
    assert report.medicine_status == status


def test_a_call_that_broke_off_is_not_held_to_have_asked():
    report = call_plan.settle(
        HealthReport(medicine_status="taken"), at("2027-01-04T10:30"), PARENT, heard_out=False
    )
    assert (report.medicine_status, report.medicine_answers) == ("unknown", [])


def test_without_confirmed_medicines_nothing_can_show_a_dose_was_taken():
    """There is no dose to put our question about, so "taken" is never shown: bad news still is."""
    report = HealthReport(medicine_status="taken", medicines_taken=["Telma"])
    for context in ({"takes_medications": True}, None):
        settled_report = call_plan.settle(report, at("2027-01-04T10:30"), context)
        assert (settled_report.medicine_status, settled_report.medicines_taken) == ("unknown", [])
    missed = HealthReport(medicine_status="missed")
    assert call_plan.settle(missed, at("2027-01-04T10:30")) == missed


def test_an_answer_naming_no_meal_cannot_hide_one_that_was_forgotten():
    confirmed = [medicine("Metformin", "after_breakfast", "after_dinner")]
    report = settled(
        heard(said("Metformin", "not said", "forgot it"), said("Metformin", "breakfast", "took it")),
        at("2027-01-04T10:30"),
        {"reminders": confirmed},
    )
    assert sorted(note(report)) == [
        ("Metformin", "breakfast", "not verified", "2027-01-04"),
        ("Metformin", "dinner", "forgot it", "2027-01-03"),
    ]
    assert report.medicine_status == "missed"


def test_an_answer_that_fitted_no_dose_does_not_settle_tonights():
    """Said at nine in the morning, on the first day of a course taken at night."""
    course = medicine("Iron", "after_dinner") | {"starts_on": "2027-01-04"}
    morning = call_plan.settle(
        heard(said("Iron", "not said", "took it")), at("2027-01-04T09:00"), {"reminders": [course]}
    )
    context = {"reminders": [course], "doses_asked": [a.model_dump() for a in morning.medicine_answers]}
    assert call_plan.plan_call(context, at("2027-01-04T22:00")).medicines == (
        "Iron (this evening after dinner)",
    )


@pytest.mark.parametrize("status", ["missed", "partial", "pending"])
def test_a_miss_heard_of_without_a_dose_outlasts_a_call_that_heard_nothing(status):
    asked = heard(said("Amlodipine", "breakfast", "no answer", "2027-01-04"))
    merged = merge_reports({"medicine_status": status}, asked)
    assert merged.medicine_status == status


def test_tonights_tablet_does_not_take_back_last_nights():
    morning = heard(said("BP tablet", "dinner", "forgot it", "2027-01-03"))
    evening = heard(said("BP tablet", "dinner", "took it", "2027-01-04"))
    merged = merge_reports(morning.model_dump(mode="json"), evening)
    assert [day for *_, day in note(merged)] == ["2027-01-03", "2027-01-04"]
    assert (merged.medicine_status, medication_score(merged)) == ("partial", 0.5)


def test_the_companion_is_told_which_doses_are_known_never_that_all_are():
    """#71: "Medicine taken" beside a request to ask about one let the model skip the question."""
    context = PARENT | {
        "timezone": INDIA,
        "doses_asked": [said("Metformin", "breakfast", "took it", "2027-01-04")],
        "today_metrics": {"coverage_report": {"known_today": ["Medicine taken"]}},
    }
    prompt = build_system_prompt(context, at("2027-01-04T15:00"))
    assert "already_known_today: Metformin (this morning after breakfast): took it\n" in prompt
    assert "Medicine taken" not in prompt
    assert "medicines_to_ask_about: Amlodipine (this morning after breakfast)\n" in prompt
    # "after breakfast" in that line says nothing of the meal.
    assert "breakfast (due)" in prompt


@pytest.mark.parametrize(
    "answer, asked_again",
    [("took it", False), ("forgot it", False), ("refused it", False), ("will take it later", True)],
)
def test_later_is_asked_again_and_an_answer_is_not(answer, asked_again):
    context = PARENT | {"doses_asked": [said("Amlodipine", "breakfast", answer, "2027-01-04")]}
    plan = call_plan.plan_call(context, at("2027-01-04T15:00"))
    assert any(entry.startswith("Amlodipine") for entry in plan.medicines) is asked_again


def test_an_earlier_calls_answers_are_dated_when_read():
    """A call saved before days were kept says only "dinner", and was made in the morning."""
    calls = [
        {
            "created_at": "2027-01-04T05:00:00+00:00",
            "extracted_data": {"medicine_answers": [said("metformin", "dinner", "took it")]},
        }
    ]
    [answer] = doses.asked_before(calls, [medicine("Metformin", "after_dinner")], INDIA)
    assert (answer["name"], answer["day"]) == ("Metformin", "2027-01-03")
    assert date.fromisoformat(answer["day"]) < date(2027, 1, 4)


async def test_one_of_two_is_not_taken_and_the_next_call_asks_about_the_other(
    backend, add_parent, add_log, monkeypatch
):
    """#72, from the end of one call to the instructions of the next."""

    async def read(system, prompt, schema):
        if schema is not ExtractedReport:
            return schema(context="Asha took a tablet.")
        return schema(
            medicines=[{"name": "Medformin", "dose": "breakfast", "answer": "took it"}],
            summary="Asha has had her tablet and poha.",
        )

    monkeypatch.setattr(summarize, "generate_json", read)
    monkeypatch.setattr(post_call, "condense_memory", _nothing)
    # Both doses come round at 09:30: the clock is set to half past ten where the parent is.
    zone = _zone_where_it_is(10)
    parent = add_parent(timezone=zone, takes_medications=False)
    reminders = [medicine("Metformin", "after_breakfast"), medicine("Amlodipine", "after_breakfast")]

    async def confirmed(parent_id):
        return reminders

    monkeypatch.setattr("app.database.get_confirmed_reminders", confirmed)
    log = add_log(parent, status="in-progress")
    _, asked = doses.to_call(reminders, datetime.now(pytz.timezone(zone)), [])
    await post_call.finalize_call(
        log["id"], await _load_parent_context(parent["id"]),
        "Assistant: Metformin li?\nUser: haan maine le li hai",
        accepted_metrics={"medicines": {"status": "confirmed", "details": ""}},
        dynamic_reschedule=None, voicemail=False,
        responded=[dose for dose in asked if dose.name == "Metformin"],
    )  # fmt: skip

    saved = log["extracted_data"]
    assert saved["medicine_status"] == "unknown"
    assert [(a["name"], a["answer"]) for a in saved["medicine_answers"]] == [
        ("Metformin", "not verified"), ("Amlodipine", "no answer")
    ]  # fmt: skip
    [row] = backend.db.rows("parent_daily_metrics")
    assert row["medication_score"] is None
    next_prompt = build_system_prompt(await _load_parent_context(parent["id"]))
    asked = next(
        line for line in next_prompt.splitlines() if line.startswith("medicines_to_ask_about")
    )
    assert "Amlodipine" in asked and "Metformin" not in asked


async def _nothing(*args):
    return None


def _zone_where_it_is(hour):
    offset = (hour - datetime.now(pytz.UTC).hour + 11) % 24 - 11
    return f"Etc/GMT{-offset:+d}" if offset else "Etc/GMT"  # the sign is reversed in these names


# --- Review 9 -----------------------------------------------------------------

DAILY = [medicine("Amlodipine", "after_breakfast")]


def daily_call(reminders, when, calls, *answers):
    """A call of the daily schedule: what it asks about, and the note it leaves in `calls`."""
    earlier = doses.asked_before(calls, reminders, INDIA)
    context = {"medicines_confirmed": True, "reminders": reminders, "doses_asked": earlier}
    asked = call_plan.plan_call(context, at(when)).medicines
    report = settled(heard(*answers), at(when), context)
    calls.append(
        {
            "created_at": at(when).astimezone(pytz.UTC).isoformat(),
            "extracted_data": report.model_dump(mode="json"),
        }
    )
    return asked, report


@pytest.mark.parametrize("clock", ["09:00", "10:00", "18:00"])
@pytest.mark.parametrize("answers", [[said("Amlodipine", "breakfast", "will take it later")], []])
def test_a_dose_left_open_is_asked_once_more_at_the_next_days_call(clock, answers):
    """R9-1: with one call a day, nothing was ever asked twice."""
    calls = []
    first, _ = daily_call(DAILY, f"2027-01-04T{clock}", calls, *answers)
    second, _ = daily_call(DAILY, f"2027-01-05T{clock}", calls)
    third, _ = daily_call(DAILY, f"2027-01-06T{clock}", calls)
    named = lambda asked: len(asked[0].split(", ")) if asked else 0
    assert (named(first), named(second), named(third)) == (1, 2, 2)
    # The third day asks about its own dose and the second day's, not about the first day's again.
    oldest = doses.asked_before(calls, DAILY, INDIA)
    days_of = {a["day"]: a["asked_on"] for a in oldest}
    assert max(len(on) for on in days_of.values()) == 2


def test_an_answered_dose_is_not_carried():
    calls = []
    daily_call(DAILY, "2027-01-04T10:00", calls, said("Amlodipine", "breakfast", "forgot it"))
    asked, _ = daily_call(DAILY, "2027-01-05T10:00", calls)
    assert asked == ("Amlodipine (this morning after breakfast)",)


def test_two_answers_for_two_days_of_one_meal_reach_both_doses():
    """The model's request has no day, so two entries for one meal are the two doses, older first."""
    calls = []
    daily_call(DAILY, "2027-01-04T10:00", calls)
    asked, report = daily_call(
        DAILY,
        "2027-01-05T10:00",
        calls,
        said("Amlodipine", "breakfast", "forgot it"),
        said("Amlodipine", "breakfast", "took it"),
    )
    assert asked == ("Amlodipine (yesterday after breakfast, this morning after breakfast)",)
    assert sorted((a.day, a.answer) for a in report.medicine_answers) == [
        ("2027-01-04", "forgot it"),
        ("2027-01-05", "not verified"),
    ]


async def test_the_next_days_call_reads_back_far_enough(backend, add_parent, add_log, monkeypatch):
    zone = _zone_where_it_is(10)
    parent = add_parent(timezone=zone, takes_medications=False)

    async def confirmed(parent_id):
        return DAILY

    monkeypatch.setattr("app.database.get_confirmed_reminders", confirmed)
    yesterday = datetime.now(pytz.timezone(zone)).date() - timedelta(days=1)
    add_log(
        parent,
        created_at=(datetime.now(pytz.UTC) - timedelta(hours=24)).isoformat(),
        extracted_data={
            "medicine_answers": [said("Amlodipine", "breakfast", "no answer", yesterday.isoformat())]
        },
    )
    prompt = build_system_prompt(await _load_parent_context(parent["id"]))
    assert "Amlodipine (yesterday after breakfast, this morning after breakfast)" in prompt


def test_ill_take_it_after_breakfast_is_about_todays_dose_and_yesterdays_stays_open():
    """R9-2, at the default call time: the call asks about yesterday's."""
    calls = []
    asked, report = daily_call(
        DAILY, "2027-01-04T09:00", calls, said("Amlodipine", "breakfast", "will take it later")
    )
    assert asked == ("Amlodipine (yesterday after breakfast)",)
    assert sorted(note(report)) == [
        ("Amlodipine", "breakfast", "due later", "2027-01-04"),
        ("Amlodipine", "breakfast", "no answer", "2027-01-03"),
    ]
    assert (report.medicine_status, report.medicines_pending) == ("unknown", [])


def test_the_night_one_ill_have_tonight_leaves_last_nights_open():
    twice = [medicine("Metformin", "after_breakfast", "after_dinner")]
    report = settled(
        heard(
            said("Metformin", "breakfast", "took it"),
            said("Metformin", "dinner", "will take it later"),
        ),
        at("2027-01-04T10:00"),
        {"reminders": twice},
    )
    assert sorted(note(report)) == [
        ("Metformin", "breakfast", "not verified", "2027-01-04"),
        ("Metformin", "dinner", "due later", "2027-01-04"),
        ("Metformin", "dinner", "no answer", "2027-01-03"),
    ]
    assert report.medicine_status == "unknown"


def test_a_dose_not_yet_due_does_not_turn_an_unverified_day_into_pending():
    twice = [medicine("Metformin", "after_breakfast", "after_dinner")]
    calls = []
    _, morning = daily_call(
        twice,
        "2027-01-04T10:00",
        calls,
        said("Metformin", "breakfast", "took it"),
        said("Metformin", "dinner", "took it"),
    )
    _, evening = daily_call(
        twice, "2027-01-04T18:30", calls, said("Metformin", "dinner", "will take it later")
    )
    merged = merge_reports(morning.model_dump(mode="json"), evening)
    assert (merged.medicine_status, medication_score(merged), merged.medicines_pending) == (
        "unknown",
        None,
        [],
    )


@pytest.mark.parametrize(
    "confirmed_as, heard_as",
    [
        ("Amlodipine", "Amlodipine tablet"),
        ("Tab. Amlodipine", "Amlodipine"),
        ("Tab Amlodipine", "Amlodipine"),
        ("Amlodipine", "Tab Amlodipine"),
        ("Telma 40", "Telma"),
        ("Telma", "Telma 40"),
        ("Vitamin D3 60K", "Vitamin D3"),
        ("Thyronorm 50 mcg", "Thyronorm"),
        ("B-12", "B12"),
    ],
)
def test_a_form_or_a_missing_strength_does_not_change_the_medicine(confirmed_as, heard_as):
    """R9-3."""
    assert doses.confirmed_name(heard_as, [confirmed_as]) == confirmed_as


@pytest.mark.parametrize(
    "heard_as, confirmed",
    [
        ("Telma", ["Telma 40", "Telma 80"]),
        ("Telma 80", ["Telma 40"]),
        ("Ecosprin", ["Ecosprin AV"]),
        ("Vitamin B 12", ["Vitamin B"]),
        ("Metphormin", ["Metformin"]),
    ],
)
def test_names_that_may_be_two_medicines_are_not_matched(heard_as, confirmed):
    assert doses.confirmed_name(heard_as, confirmed) == heard_as


@pytest.mark.parametrize("name", ["BP tablet", "blood pressure tablet", "the tablet", "Tablet"])
def test_a_general_name_is_the_one_dose_left_to_hear_of(name):
    report = settled(
        heard(said(name, "breakfast", "took it")), at("2027-01-04T10:30"), {"reminders": DAILY}
    )
    assert note(report) == [("Amlodipine", "breakfast", "not verified", "2027-01-04")]
    assert report.medicine_status == "unknown"


def test_a_general_name_is_never_a_guess_between_two():
    report = settled(
        heard(said("BP tablet", "breakfast", "took it")), at("2027-01-04T10:30"), PARENT
    )
    # "Took it" of we know not which is left out, and both are still to be asked about.
    assert sorted((name, answer) for name, _, answer, _ in note(report)) == [
        ("Amlodipine", "no answer"), ("Metformin", "no answer")]
    assert report.medicine_status == "unknown"


def test_a_general_name_is_the_medicine_not_already_named():
    report = settled(
        heard(said("Metformin", "breakfast", "took it"), said("BP tablet", "breakfast", "took it")),
        at("2027-01-04T10:30"),
        PARENT,
    )
    assert sorted(name for name, *_ in note(report)) == ["Amlodipine", "Metformin"]
    assert report.medicine_status == "unknown"


@pytest.mark.parametrize("case", SHARED["by_day"], ids=lambda case: case["name"])
def test_each_answer_counts_on_the_day_of_its_dose(case):
    """R9-5, on the cases the dashboard's test reads too."""
    days: dict[str, dict] = {}
    for call in case["calls"]:
        status, taken, pending = doses.tally(call["answers"], call.get("heard"))
        report = HealthReport(
            medicine_status=status,
            medicines_taken=taken,
            medicines_pending=pending,
            medicine_answers=call["answers"],
        )
        for day, part in doses.by_day(report, metrics_date(INDIA, datetime.fromisoformat(call["at"]))).items():
            older = days.get(day)
            days[day] = (merge_reports(older, part) if older else part).model_dump(mode="json")
    assert {day: report["medicine_status"] for day, report in days.items()} == case["days"]


async def test_a_late_answer_changes_the_row_of_its_dose(backend, add_parent):
    """R9-5: said on Friday, forgotten on Thursday night. Thursday's row is the one that changes."""
    parent = add_parent(timezone=INDIA)

    def row(day):
        return next(r for r in backend.db.rows("parent_daily_metrics") if r["date"] == day)

    thursday = heard(
        said("Metformin", "breakfast", "took it", "2027-01-07"), mood="Cheerful", mood_score=4
    )
    thursday.medicine_status = "taken"
    await process_call_report(parent, thursday, at("2027-01-07T10:00"))
    friday = heard(
        said("Metformin", "breakfast", "took it", "2027-01-08"),
        said("Metformin", "dinner", "forgot it", "2027-01-07"),
        said("Metformin", "dinner", "forgot it", "2027-01-05"),
    )
    friday.medicine_status = "partial"
    await process_call_report(parent, friday, at("2027-01-08T10:00"))

    assert (row("2027-01-07")["medication_score"], row("2027-01-07")["mood_score"]) == (0.5, 4)
    assert row("2027-01-07")["vitality_score"] == 85
    assert (row("2027-01-08")["medication_score"], row("2027-01-08")["vitality_score"]) == (1.0, 100)
    # A day nobody was called has its medicines and nothing made up about the rest of it.
    assert (row("2027-01-05")["medication_score"], row("2027-01-05")["vitality_score"]) == (0.0, None)


@pytest.mark.parametrize("meal", ["breakfast", "not said"])
def test_a_general_name_is_still_the_one_medicine_when_yesterdays_dose_is_open_too(meal):
    """R9-1 carries a dose over, so one medicine can have two open: the name is no less certain."""
    calls = []
    daily_call(DAILY, "2027-01-04T10:00", calls)
    _, report = daily_call(DAILY, "2027-01-05T10:00", calls, said("BP tablet", meal, "took it"))
    assert sorted(note(report)) == [
        ("Amlodipine", "breakfast", "no answer", "2027-01-04"),
        ("Amlodipine", "breakfast", "not verified", "2027-01-05"),
    ]


@pytest.mark.parametrize("seed", range(8))
def test_no_dose_is_asked_about_on_a_third_day_whenever_the_calls_come(seed):
    """R9-1's other half, for any hours and any number of calls a day, none of them answered."""
    rng = random.Random(seed)
    reminders = [medicine("Amlodipine", "after_breakfast", "after_dinner", "bedtime")]
    calls = []
    for day in range(4, 18):
        for hour in sorted(rng.sample(range(24), rng.randint(1, 3))):
            now = at(f"2027-01-{day:02}T{hour:02}:{rng.randrange(60):02}")
            recent = [c for c in calls if datetime.fromisoformat(c["created_at"]) >= now - doses.CARRY]
            daily_call(reminders, f"{now:%Y-%m-%dT%H:%M}", recent)
            calls += [c for c in recent if c not in calls]
    asked_on = {}
    for call in calls:
        when = datetime.fromisoformat(call["created_at"]).astimezone(pytz.timezone(INDIA))
        for answer in call["extracted_data"]["medicine_answers"]:
            asked_on.setdefault((answer["dose"], answer["day"]), set()).add((when - timedelta(hours=4)).date())
    assert max(len(days) for days in asked_on.values()) == 2


def test_answered_doses_stop_repeats_without_ever_becoming_taken():
    earlier, counts = [], []
    for day in range(4, 7):
        when = at(f"2027-01-0{day}T10:30")
        _, due = doses.to_call(TWO, when, earlier)
        counts.append(len(due))
        report = call_plan.settle(
            HealthReport(medicine_status="taken", medicines_taken=["Metformin"],
                         medicine_answers=[d.answer("took it") for d in due]),
            when, PARENT | {"doses_asked": earlier}, responded=tuple(due))
        assert {a.answer for a in report.medicine_answers} == {"not verified"}
        assert report.medicine_status == "unknown" and not report.medicines_taken
        assert medication_score(report) is None
        earlier.extend(a.model_dump() | {"asked_on": [when.date().isoformat()]} for a in report.medicine_answers)
    assert counts == [2, 2, 2]


@pytest.mark.parametrize("bad", ["forgot it", "refused it", "will take it later"])
def test_bad_news_outranks_a_response_in_either_order(bad):
    when = at("2027-01-04T10:30")
    _, due = doses.to_call(TWO, when, [])
    dose = next(iter(due))
    report = call_plan.settle(heard(dose.answer(bad), dose.answer("took it")), when, PARENT, responded=[dose])
    assert {a.answer for a in report.medicine_answers} == {bad, "no answer"}
    for left, right in [(bad, "not verified"), ("not verified", bad)]:
        assert doses.newer_wins([dose.answer(left)], [dose.answer(right)]) == [dose.answer(bad)]
