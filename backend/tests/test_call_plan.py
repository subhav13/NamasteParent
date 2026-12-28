from datetime import datetime, timedelta

import pytest
import pytz

from app import database
from app.schemas import HealthReport
from app.services import call_plan, post_call, summarize
from app.services.metrics_service import medication_score, merge_reports
from app.services.summarize import ExtractedReport, to_report
from app.voice.agent import _load_parent_context
from app.voice.prompts import build_system_prompt

INDIA = "Asia/Kolkata"


def at(text):
    return pytz.timezone(INDIA).localize(datetime.fromisoformat(text))


def answers(*given):
    return [{"name": name, "dose": dose, "answer": answer} for name, dose, answer in given]


@pytest.mark.parametrize(
    "clock, asked, not_yet",
    [
        ("09:00", [], "breakfast, lunch, dinner"),
        ("10:30", ["breakfast"], "lunch, dinner"),
        ("15:00", ["breakfast", "lunch"], "dinner"),
        ("21:30", ["breakfast", "lunch", "dinner"], ""),
    ],
)
def test_the_prompt_names_what_not_to_ask(clock, asked, not_yet):
    prompt = build_system_prompt({"timezone": INDIA}, at(f"2026-10-05T{clock}"))
    for meal in ("breakfast", "lunch", "dinner"):
        assert (f"{meal} (due)" in prompt) == (meal in asked)
    assert (f"Not yet time for: {not_yet}." in prompt) == bool(not_yet)
    assert ("Not yet time for" in prompt) == bool(not_yet)


INVENTED = HealthReport(
    breakfast_items=["poha"],
    lunch_items=["rice"],
    dinner_items=["a tablet"],
    skipped_meals=["Lunch", "dinner"],
)


@pytest.mark.parametrize(
    "clock, lunch, dinner, skipped",
    [
        ("09:45", [], [], []),  # breakfast is not due until 10, but it can have been eaten
        ("10:30", [], [], []),
        ("11:30", ["rice"], [], []),
        ("15:00", ["rice"], [], ["Lunch"]),
        ("21:30", ["rice"], ["a tablet"], ["Lunch", "dinner"]),
        # Before 4 a.m. the call closes the day before, when every meal had come.
        ("02:00", ["rice"], ["a tablet"], ["Lunch", "dinner"]),
    ],
)
def test_a_note_cannot_report_a_meal_the_clock_has_not_reached(clock, lunch, dinner, skipped):
    report = call_plan.settle(INVENTED, at(f"2026-10-05T{clock}"))
    assert report.breakfast_items == ["poha"]
    assert (report.lunch_items, report.dinner_items) == (lunch, dinner)
    assert report.skipped_meals == skipped


async def test_the_clock_of_the_call_is_applied_to_the_saved_note(
    backend, queue, add_parent, add_log, monkeypatch
):
    """Read whenever it is read: a lunch is not "skipped" in a call made at half past ten."""
    extracted = ExtractedReport(
        medicines=[],
        summary="Asha has had poha this morning.",
        breakfast_items=["poha"],
        dinner_items=["a tablet"],
        skipped_meals=["lunch"],
    )

    async def extract(system, prompt, schema):
        return extracted if schema is ExtractedReport else schema(context="")

    monkeypatch.setattr(summarize, "generate_json", extract)
    parent = add_parent(timezone=INDIA)
    log = add_log(parent, status="in-progress", created_at="2026-10-05T05:00:00+00:00")
    await post_call.finalize_call(
        log["id"], dict(parent), "Assistant: nashta?\nUser: haan maine nashta kar liya hai",
        accepted_metrics={}, dynamic_reschedule=None, voicemail=False,
    )  # fmt: skip
    saved = log["extracted_data"]
    assert (saved["breakfast_items"], saved["dinner_items"], saved["skipped_meals"]) == (
        ["poha"], [], []
    )  # fmt: skip
    # The row belongs to the day of the call, not to the day it was read.
    assert [row["date"] for row in backend.db.rows("parent_daily_metrics")] == ["2026-10-05"]


@pytest.mark.parametrize(
    "given, status, score",
    [
        ((("Calcium", "lunch", "forgot it"),), "missed", 0.0),
        (
            (("Calcium", "lunch", "forgot it"), ("Metformin", "dinner", "took it")),
            "missed",
            0.0,
        ),
        ((("Metformin", "dinner", "will take it later"),), "pending", None),
        ((("Metformin", "dinner", "took it"),), "unknown", None),
        ((("Metformin", "dinner", "refused it"),), "missed", 0.0),
        ((), "unknown", None),
    ],
)
def test_a_forgotten_dose_is_drawn_not_left_blank(given, status, score):
    summary = "Asha was asked about the medicines."
    report = to_report(ExtractedReport(medicines=answers(*given), summary=summary))
    assert [a.model_dump(exclude_none=True) for a in report.medicine_answers] == [
        a | {"answer": "no answer"} if a["answer"] == "took it" else a for a in answers(*given)]
    assert (report.medicine_status, medication_score(report)) == (status, score)


def test_two_calls_keep_one_answer_for_each_dose():
    morning = HealthReport(
        medicine_status="pending",
        medicine_answers=answers(
            ("Calcium", "lunch", "forgot it"), ("Metformin", "breakfast", "will take it later")
        ),
    )
    evening = HealthReport(
        medicine_status="taken",
        medicine_answers=answers(("metformin", "breakfast", "took it")),
    )
    merged = merge_reports(morning.model_dump(mode="json"), evening)
    assert [a.model_dump(exclude_none=True) for a in merged.medicine_answers] == answers(
        ("Calcium", "lunch", "forgot it"), ("metformin", "breakfast", "took it")
    )
    assert medication_score(merged) == 0.5


@pytest.mark.parametrize(
    "morning,evening,status,score",
    [
        # Taken after all: the same dose, or a call that did not say which one it meant.
        (("dinner", "forgot it"), ("dinner", "took it"), "missed", 0.0),
        (("dinner", "forgot it"), ("not said", "took it"), "missed", 0.0),
        (("not said", "took it"), ("dinner", "forgot it"), "missed", 0.0),
        # Two doses: taking one does not take back having forgotten the other.
        (("breakfast", "forgot it"), ("dinner", "took it"), "missed", 0.0),
        (("breakfast", "took it"), ("dinner", "forgot it"), "missed", 0.0),
    ],
)
def test_two_calls_agree_about_the_status_and_the_chart(morning, evening, status, score):
    def heard(dose, answer):
        given = answers(("Metformin", dose, answer))
        return to_report(ExtractedReport(medicines=given, summary="Asha was asked about it."))

    merged = merge_reports(heard(*morning).model_dump(mode="json"), heard(*evening))
    assert (merged.medicine_status, medication_score(merged)) == (status, score)


async def test_a_call_learns_which_doses_are_answered(db, add_parent, add_log):
    parent = add_parent(timezone=INDIA)
    now = database.utc_now()
    ago = {hours: (now - timedelta(hours=hours)).isoformat() for hours in (1, 5, 30)}
    heard = {30: ("Iron", "took it"), 5: ("Calcium", "forgot it"), 1: ("Zinc", "will take it later")}
    for hours, (name, answer) in heard.items():
        add_log(parent, created_at=ago[hours], extracted_data={"medicine_answers": answers((name, "breakfast", answer))})
    context = await _load_parent_context(parent["id"])
    # Forgotten is an answer and later is not one. A call of the day before still counts, for the
    # dose it may have left open.
    assert sorted((a["name"], a["answer"]) for a in context["doses_asked"]) == [
        ("Calcium", "forgot it"), ("Iron", "took it"), ("Zinc", "will take it later")
    ]  # fmt: skip
