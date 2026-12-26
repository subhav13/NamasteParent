"""A dose is a medicine, a meal and a day: what is asked, what is known and what it adds up to."""

from datetime import date, datetime

import pytest
import pytz

from app.schemas import HealthReport
from app.services import call_plan, doses, post_call, summarize
from app.services.metrics_service import medication_score, merge_reports
from app.services.summarize import ExtractedReport
from app.voice.agent import _load_parent_context
from app.voice.prompts import build_system_prompt

INDIA = "Asia/Kolkata"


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


def note(report: HealthReport):
    return [(a.name, a.dose, a.answer, a.day) for a in report.medicine_answers]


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
                               ["Metformin"])
             for meal in ("breakfast", "not said")}  # fmt: skip
    assert (meals["breakfast"]["day"], meals["not said"]["dose"], meals["not said"]["day"]) == (
        "2027-01-03", "dinner", "2027-01-03"
    )  # fmt: skip


def heard(*answers, **more):
    return HealthReport(medicine_answers=list(answers), **more)


def test_taken_needs_an_answer_for_every_dose_that_was_due():
    report = call_plan.settle(
        heard(said("Medformin", "breakfast", "took it"), medicine_status="taken"),
        at("2027-01-04T10:30"),
        PARENT,
    )
    assert note(report) == [
        ("Metformin", "breakfast", "took it", "2027-01-04"),
        ("Amlodipine", "breakfast", "no answer", "2027-01-04"),
    ]
    assert (report.medicine_status, medication_score(report)) == ("unknown", None)
    assert (report.medicines_taken, report.medicines_pending) == (["Metformin"], [])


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


def test_without_confirmed_medicines_the_tick_box_works_as_before():
    report = HealthReport(medicine_status="taken")
    assert call_plan.settle(report, at("2027-01-04T10:30"), {"takes_medications": True}) == report
    assert call_plan.settle(report, at("2027-01-04T10:30")) == report


def test_an_answer_naming_no_meal_cannot_hide_one_that_was_forgotten():
    confirmed = [medicine("Metformin", "after_breakfast", "after_dinner")]
    report = call_plan.settle(
        heard(said("Metformin", "not said", "forgot it"), said("Metformin", "breakfast", "took it")),
        at("2027-01-04T10:30"),
        {"reminders": confirmed},
    )
    assert sorted(note(report)) == [
        ("Metformin", "breakfast", "took it", "2027-01-04"),
        ("Metformin", "dinner", "forgot it", "2027-01-03"),
    ]
    assert report.medicine_status == "partial"


def test_an_answer_that_fitted_no_dose_does_not_settle_tonights():
    """Said at nine in the morning, on the first day of a course taken at night."""
    course = medicine("Iron", "after_dinner") | {"starts_on": "2027-01-04"}
    morning = call_plan.settle(
        heard(said("Iron", "not said", "took it")), at("2027-01-04T09:00"), {"reminders": [course]}
    )
    context = {"reminders": [course], "doses_answered": [a.model_dump() for a in morning.medicine_answers]}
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
        "doses_answered": [said("Metformin", "breakfast", "took it", "2027-01-04")],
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
    context = PARENT | {"doses_answered": [said("Amlodipine", "breakfast", answer, "2027-01-04")]}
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
    [answer] = doses.answered(calls, [medicine("Metformin", "after_dinner")], INDIA)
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
    await post_call.finalize_call(
        log["id"], await _load_parent_context(parent["id"]),
        "Assistant: Metformin li?\nUser: haan maine le li hai",
        accepted_metrics={"medicines": {"status": "confirmed", "details": ""}},
        dynamic_reschedule=None, voicemail=False,
    )  # fmt: skip

    saved = log["extracted_data"]
    assert saved["medicine_status"] == "unknown"
    assert [(a["name"], a["answer"]) for a in saved["medicine_answers"]] == [
        ("Metformin", "took it"), ("Amlodipine", "no answer")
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
