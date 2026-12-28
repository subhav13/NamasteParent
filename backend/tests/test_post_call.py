from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlite_db import db_error

from app import database
from app.schemas import HealthReport
from app.services import call_notes, call_workers, doses, memory_service, post_call, summarize
from app.services.llm_json import LLMUnavailable
from app.services.summarize import ExtractedReport

TRANSCRIPT = "Assistant: Namaste\nUser: haan maine nashta kar liya hai"
RESCHEDULE = {"delay_minutes": 30, "reason": "busy", "rescheduled_at": "x", "scheduled_for": "y"}


@pytest.fixture
def llm(monkeypatch):
    report = ExtractedReport(
        medicines=[],
        summary="Asha had a good breakfast.",
        mood="Good",
        mood_score=4,
        breakfast_items=["poha"],
    )

    async def extract(system, prompt, schema):
        return report

    async def condense(system, prompt, schema):
        return schema(context="Asha had poha.")

    monkeypatch.setattr(summarize, "generate_json", extract)
    monkeypatch.setattr(memory_service, "generate_json", condense)
    return report


async def finalize(parent, log, transcript=TRANSCRIPT, **values):
    options = {"accepted_metrics": {}, "dynamic_reschedule": None, "voicemail": False} | values
    await post_call.finalize_call(log["id"], dict(parent), transcript, **options)


@pytest.mark.asyncio
async def test_completed_call(backend, queue, llm, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, accepted_metrics={"meds": {"status": "confirmed", "details": ""}})
    assert log["status"] == "completed"
    assert log["summary"] == f"Asha spoke with Asha. Breakfast: poha. {call_notes.UNVERIFIED}"
    assert log["extracted_data"]["medicine_status"] == "unknown"  # no question of ours showed it
    assert parent["next_call_at"] and parent["call_count"] == 1
    assert backend.db.rows("parent_daily_metrics")[0]["vitality_score"] == 100
    memory = backend.db.rows("parent_dynamic_memory")[0]
    assert (memory["call_count"], memory["rolling_short_term_context"]) == (1, log["summary"])
    assert parent["allow_audio_recording"] is None
    assert queue == []


@pytest.mark.asyncio
@pytest.mark.parametrize("language, name", [("ta-IN", "Tamil"), (None, "Hindi")])
async def test_notes_are_asked_for_in_english(
    backend, llm, add_parent, add_log, monkeypatch, language, name
):
    """Scores, moods and warnings look for English words, whatever language was spoken."""
    asked = {}

    def recording(key, answer):
        async def generate(system, prompt, schema):
            asked[key] = (system, prompt)
            return await answer(system, prompt, schema)

        return generate

    monkeypatch.setattr(summarize, "generate_json", recording("report", summarize.generate_json))
    monkeypatch.setattr(
        memory_service, "generate_json", recording("memory", memory_service.generate_json)
    )
    parent = add_parent(language=language)
    await finalize(parent, add_log(parent, status="in-progress"))
    system, prompt = asked["report"]
    assert "Write every field in English" in system
    assert f"Call language: {name}\n" in prompt
    note_rules = asked["memory"][0]
    assert "English" in note_rules and "Hinglish" not in note_rules


@pytest.mark.asyncio
async def test_completed_manual_call_keeps_the_schedule(backend, llm, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress", is_ad_hoc=True)
    await finalize(parent, log)
    assert log["status"] == "completed" and parent["next_call_at"] is None


@pytest.mark.asyncio
async def test_transcript_survives_an_llm_outage(backend, add_parent, add_log, monkeypatch):
    async def unavailable(*args):
        raise LLMUnavailable()

    monkeypatch.setattr(summarize, "generate_json", unavailable)
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log)
    assert (log["status"], log["transcript"]) == ("completed", TRANSCRIPT)
    assert log["summary"] == post_call.NO_SUMMARY
    assert backend.db.rows("parent_daily_metrics") == []


@pytest.mark.parametrize(
    "transcript,values",
    [
        (TRANSCRIPT, {"voicemail": True}),
        ("", {}),
        ("Assistant: hello\nUser: haan ji", {}),
    ],
)
@pytest.mark.asyncio
async def test_failed_session_is_retried_once(
    backend, queue, add_parent, add_log, transcript, values
):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, transcript, **values)
    await finalize(parent, log, transcript, **values)
    assert log["status"] == "failed" and len(queue) == 1


@pytest.mark.parametrize("answered", [False, True])
@pytest.mark.asyncio
async def test_call_that_broke_down(backend, queue, llm, add_parent, add_log, answered):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    accepted = {"meds": {"status": "confirmed", "details": ""}} if answered else {}
    await finalize(parent, log, assistant_failed=True, accepted_metrics=accepted)
    assert log["status"] == ("completed" if answered else "failed")
    assert log["transcript"] == TRANSCRIPT
    assert [t.path for t in queue] == ([] if answered else ["/api/calls/execute-retry"])


@pytest.mark.asyncio
async def test_reschedule_queues_a_callback(backend, queue, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, dynamic_reschedule=RESCHEDULE)
    assert [t.path for t in queue] == ["/api/calls/execute-busy-callback"]
    assert log["extracted_data"]["dynamic_reschedule"] == RESCHEDULE
    assert log["extracted_data"]["retry_chain_cancelled"] is True


@pytest.mark.asyncio
async def test_reschedule_that_cannot_queue_falls_back_to_retry(
    backend, queue, add_parent, add_log, monkeypatch
):
    async def refuse(*args, **kwargs):
        return False

    monkeypatch.setattr(post_call, "schedule_busy_callback_task", refuse)
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, dynamic_reschedule=RESCHEDULE)
    assert [t.path for t in queue] == ["/api/calls/execute-retry"]


@pytest.mark.parametrize("spoken", [True, False])
@pytest.mark.asyncio
async def test_recording_refusal(backend, llm, add_parent, add_log, monkeypatch, spoken):
    deleted = []
    monkeypatch.setattr(post_call, "delete_recording", lambda url: deleted.append(url) or True)
    llm.explicit_recording_refusal = not spoken
    parent = add_parent(allow_audio_recording=True)
    log = add_log(parent, status="in-progress", recording_url="https://api.piopiy.com/a.mp3")
    transcript = "User: please record mat karo mujhe" if spoken else TRANSCRIPT
    await finalize(parent, log, transcript)
    assert parent["allow_audio_recording"] is False
    assert deleted and log["recording_url"] is None


@pytest.mark.asyncio
async def test_late_transcript_is_kept_without_reprocessing(backend, queue, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="failed")
    await finalize(parent, log)
    assert (log["status"], log["transcript"]) == ("failed", TRANSCRIPT)
    assert queue == []


@pytest.mark.asyncio
async def test_abort_call(backend, queue, add_parent, add_log):
    log = add_log(add_parent(), status="in-progress")
    await post_call.abort_call(log["id"], None, "no context")
    await post_call.abort_call(log["id"], None, "again")
    await post_call.abort_call("unknown", None, "missing")
    assert log["status"] == "failed" and len(queue) == 1


ATE = {"breakfast": {"status": "confirmed", "details": "poha"}}
SHORT = "Assistant: nashta hua?\nUser: haan ji"


@pytest.mark.parametrize("queued", [True, False])
@pytest.mark.asyncio
async def test_answers_survive_a_callback(backend, queue, add_parent, add_log, monkeypatch, queued):
    if not queued:

        async def refuse(*args, **kwargs):
            return False

        monkeypatch.setattr(post_call, "schedule_busy_callback_task", refuse)
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, accepted_metrics=ATE, dynamic_reschedule=RESCHEDULE)
    assert backend.db.rows("parent_daily_metrics")[0]["raw_report"]["breakfast_items"] == ["poha"]
    assert log["extracted_data"]["breakfast_items"] == ["poha"]
    assert bool(log["extracted_data"].get("dynamic_reschedule")) is queued


@pytest.mark.asyncio
async def test_one_recorded_answer_is_enough(backend, queue, llm, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, SHORT, accepted_metrics=ATE)
    assert log["status"] == "completed" and queue == []


@pytest.mark.parametrize(
    "values",
    [
        {"accepted_metrics": {"meds": {"status": "unavailable", "details": ""}}},
        {"accepted_metrics": ATE, "voicemail": True},
    ],
)
@pytest.mark.asyncio
async def test_a_non_answer_does_not_make_a_call_successful(
    backend, queue, add_parent, add_log, values
):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, SHORT, **values)
    assert log["status"] == "failed" and len(queue) == 1
    assert backend.db.rows("parent_daily_metrics") == []


@pytest.mark.parametrize(
    "broken",
    [("call_logs", "update", 1), ("parents", "select", 2), ("parents", "update", 1)],
)
@pytest.mark.asyncio
async def test_a_brief_database_error_is_ridden_out(backend, queue, llm, add_parent, add_log, broken):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    table, op, times = broken
    backend.db.fail(table, op, db_error("XX000"), times=times)
    await finalize(parent, log)
    assert (log["status"], log["summary"]) == ("completed", "Asha had a good breakfast.")
    assert parent["call_count"] == 1 and queue == []


@pytest.mark.asyncio
async def test_a_write_that_landed_but_reported_an_error(backend, queue, llm, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    backend.db.lose_response("call_logs", "update", db_error("XX000"))  # the claim
    await finalize(parent, log)
    assert (log["status"], log["summary"]) == ("completed", "Asha had a good breakfast.")
    assert queue == []


@pytest.mark.asyncio
async def test_failing_to_save_never_rings_the_parent_again(backend, queue, llm, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    backend.db.fail("parents", "select", db_error("XX000"), times=99)
    await finalize(parent, log)
    assert (log["status"], log["summary"]) == ("completed", post_call.NOT_PROCESSED)
    assert log["transcript"] == TRANSCRIPT and queue == []


@pytest.mark.asyncio
async def test_an_error_after_queueing_a_callback_adds_no_retry(
    backend, queue, add_parent, add_log, monkeypatch
):
    real = post_call.fail_call_once
    calls = []

    async def fail_once(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise db_error("XX000")
        return await real(*args, **kwargs)

    monkeypatch.setattr(post_call, "fail_call_once", fail_once)
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, dynamic_reschedule=RESCHEDULE)
    assert log["status"] == "failed"
    assert [t.path for t in queue] == ["/api/calls/execute-busy-callback"]


@pytest.fixture
def outage(backend, monkeypatch):
    """Cuts the database off for a while, on a clock that only waiting moves."""
    now = [0.0]

    async def sleep(seconds):
        now[0] += seconds

    monkeypatch.setattr(database, "_sleep", sleep)
    monkeypatch.setattr(database, "_clock", lambda: now[0])

    def start(seconds):
        real, until = backend.db.run, now[0] + seconds

        def run(statement):
            if now[0] < until:
                raise db_error(None, "D1 could not be reached (ConnectError).")
            return real(statement)

        monkeypatch.setattr(backend.db, "run", run)

    return SimpleNamespace(start=start, waited=lambda: now[0])


@pytest.mark.parametrize("seconds", [10, 5 * 60])
@pytest.mark.asyncio
async def test_a_call_that_ends_during_an_outage_is_saved_afterwards(
    backend, queue, llm, outage, add_parent, add_log, seconds
):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    context = dict(parent)
    outage.start(seconds)
    await post_call.finalize_call(
        log["id"], context, TRANSCRIPT, accepted_metrics=ATE,
        dynamic_reschedule=None, voicemail=False,
    )
    assert (log["status"], log["transcript"]) == ("completed", TRANSCRIPT)
    assert log["extracted_data"]["breakfast_items"] == ["poha"]
    assert outage.waited() >= seconds

    log["created_at"] = (database.utc_now() - timedelta(minutes=31)).isoformat()
    assert await call_workers.recover_stuck_calls() == 0 and queue == []


@pytest.mark.asyncio
async def test_an_outage_is_not_waited_out_for_ever(backend, outage, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    context = dict(parent)
    outage.start(24 * 60 * 60)
    await post_call.finalize_call(
        log["id"], context, TRANSCRIPT, accepted_metrics={},
        dynamic_reschedule=None, voicemail=False,
    )  # gives up without raising
    patience = database.OUTAGE_PATIENCE_SECONDS
    assert patience - database.MAX_OUTAGE_DELAY_SECONDS <= outage.waited() <= patience


@pytest.mark.asyncio
async def test_a_broken_rule_is_not_waited_out(backend, outage, add_parent, add_log):
    log = add_log(add_parent(), status="in-progress")
    backend.db.fail("call_logs", "update", db_error("23514"), times=99)
    await post_call.finalize_call(
        log["id"], {"id": log["parent_id"]}, TRANSCRIPT, accepted_metrics={},
        dynamic_reschedule=None, voicemail=False,
    )
    assert outage.waited() == 0


def test_the_wait_ends_before_the_sweep_for_stuck_calls():
    from app.voice.agent import MAX_CALL_SECONDS

    ringing, one_slow_attempt = 90, 30
    longest = ringing + MAX_CALL_SECONDS + database.OUTAGE_PATIENCE_SECONDS + one_slow_attempt
    assert longest < call_workers.LIVE_STUCK_AFTER.total_seconds()


MORNING_PARENT = {"name": "Sunita", "takes_medications": True, "reminders": [
    {"kind": "medicine", "title": "Telma", "slots": ["after_breakfast"], "starts_on": "2026-01-01",
     "ends_on": None}]}
NOON = datetime(2027, 1, 4, 12, 0)
PLAIN = "Asha spoke with Sunita. Medicines not verified. Please check with your parent."


def shown(**written) -> HealthReport:
    return post_call._medicines_left_out(HealthReport(**written), MORNING_PARENT)


@pytest.mark.parametrize("summary", [
    "Sunita was asked about her Telma. She took it this morning after breakfast.",
    "She slept well. She took it this morning after breakfast.",
    "She had poha and took everything on time.",
    "Her morning dose is done and she is cheerful.",
    "She has had it already and is cheerful.",
    "Everything is in order for today.",
])
def test_while_a_dose_is_unproven_none_of_the_models_summary_is_shown(summary):
    assert shown(summary=summary).summary == PLAIN


def test_the_summary_written_in_its_place_keeps_what_the_family_should_know():
    report = shown(summary="Sunita took a walk. She took her Telma.", concerns=["right knee pain"],
                   mobility_issues=["difficulty climbing stairs", "right knee pain"],
                   breakfast_items=["poha", "tea"], skipped_meals=["lunch"], sleep_score=2, mood_score=4)
    assert report.summary == (
        "Asha spoke with Sunita. Worries: right knee pain; difficulty climbing stairs. "
        "Breakfast: poha, tea. Skipped: lunch. Sleep: poor. Mood: good. "
        "Medicines not verified. Please check with your parent.")


def test_what_names_a_medicine_is_left_out_of_the_other_fields_and_the_worries_stay():
    report = shown(summary="Sunita had poha.", hydration_activity="Took her Telma with water",
                   sleep="Poor, took two hours to fall asleep", social_isolation_check="Takes a walk alone",
                   breakfast_items=["poha", "Telma tablet"], concerns=["Forgot her BP tablet"],
                   mobility_issues=["knee pain"])
    assert report.hydration_activity == "Unknown" and report.breakfast_items == ["poha"]
    assert (report.sleep, report.social_isolation_check) == (
        "Poor, took two hours to fall asleep", "Takes a walk alone")
    assert report.concerns == [call_notes.FOLLOW_UP] and report.mobility_issues == ["knee pain"]
    assert "Telma" not in report.summary and "tablet" not in report.summary


def test_even_an_explicit_claim_is_not_shown():
    _, asked = doses.to_call(MORNING_PARENT["reminders"], NOON, [])
    assert asked
    written = "She took her Telma this morning."
    assert shown(summary=written).summary == PLAIN


@pytest.mark.parametrize("provider", ["gemini_live", "sarvam"])
async def test_neither_provider_can_promote_a_reader_claim(backend, llm, add_parent, add_log, monkeypatch, provider):
    from config import settings
    monkeypatch.setattr(settings, "VOICE_PROVIDER", provider)
    parent = add_parent(takes_medications=False)
    log = add_log(parent, status="in-progress")
    llm.summary = "She took it this morning."
    llm.concerns = ["knee pain", "She took it"]
    llm.breakfast_items = ["poha", "BP tablet"]
    llm.sleep_grade = "good"
    llm.medicines = ExtractedReport(summary=llm.summary, medicines=[{"name": "Iron", "answer": "took it"}]).medicines
    await finalize(parent, log, transcript="Assistant: Tablet?\\nUser: Yes I took it",
                   accepted_metrics={"meds": {"status": "confirmed", "details": "taken"}})
    note = log["extracted_data"]
    assert note["medicines_taken"] == [] and note["medicine_status"] == "unknown"
    assert note["concerns"] == ["knee pain", call_notes.FOLLOW_UP] and note["breakfast_items"] == ["poha"]
    assert "Sleep: good" in log["summary"]
    assert "not verified" in log["summary"] and "took it" not in log["summary"]
    assert "took it" not in backend.db.rows("parent_dynamic_memory")[0]["rolling_short_term_context"]
    assert call_notes._translated(log, ["She took her tablet.", "knee pain"])[0] == log["summary"]


async def test_a_voicemail_cannot_close_a_question(backend, llm, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, voicemail=True, responded=[doses.Dose("Iron", "breakfast", NOON.date())])
    assert not (log.get("extracted_data") or {}).get("medicine_answers")


@pytest.mark.parametrize("concern", [
    "Chest pain after taking BP medicine", "Severe dizziness after Telma",
    "Low blood sugar", "Taken to hospital after a fall",
    "She took both this morning and now feels dizzy.", "Took her calcium twice",
])
async def test_r23_suppressed_words_leave_an_actionable_concern(backend, llm, add_parent, add_log, concern):
    from app.services.metrics_service import assess, build_coverage
    parent = add_parent(takes_medications=True)
    log = add_log(parent, status="in-progress")
    llm.concerns = [concern, "knee pain"]
    llm.summary = "She took both this morning."
    await finalize(parent, log)
    report = HealthReport(**log["extracted_data"])
    assert report.vitality_score < 95
    urgent = concern.startswith(("Chest", "Severe", "Low", "Taken"))
    assert assess(build_coverage(report))["risk_level"] == ("high" if urgent else "medium")
    memory = backend.db.rows("parent_dynamic_memory")[0]["rolling_short_term_context"]
    translated = call_notes._translated(log, ["सुबह दोनों ले लीं।"])
    for text in [memory, log["summary"], translated[0], str(report.concerns)]:
        assert "knee pain" in text
        if urgent:
            assert "Urgent follow-up" in text or "Low blood sugar" in text
        else:
            assert call_notes.FOLLOW_UP in text
        assert "took" not in text.lower() and "ले लीं" not in text


def test_r23_tea_without_sugar_is_food():
    report = HealthReport(summary="Tea without sugar.", breakfast_items=["tea without sugar"])
    assert post_call._medicines_left_out(report, {"takes_medications": False}) == report


async def test_r23_emergency_beats_busy_and_reader_failure(backend, llm, add_parent, add_log, monkeypatch):
    parent = add_parent()
    log = add_log(parent, status="in-progress")

    async def unavailable(*args, **kwargs):
        raise LLMUnavailable("offline")

    monkeypatch.setattr(post_call, "summarize_transcript", unavailable)
    await finalize(parent, log, transcript="User: Help", emergency=True,
                   assistant_failed=True, dynamic_reschedule=RESCHEDULE)
    assert log["status"] == "completed"
    assert "Emergency" in log["summary"] and log["extracted_data"]["concerns"]
    assert "dynamic_reschedule" not in log["extracted_data"]


@pytest.mark.parametrize("summary", ["She has chest pain and took both this morning.",
                                     "She was taken to hospital after falling."])
async def test_r24_concern_only_in_summary(backend, llm, add_parent, add_log, summary):
    parent = add_parent(takes_medications=True)
    log = add_log(parent, status="in-progress")
    llm.summary, llm.concerns = summary, []
    await finalize(parent, log)
    assert log["extracted_data"]["vitality_score"] < 100
    assert "Urgent follow-up" in log["summary"] and "took" not in log["summary"]
    assert backend.db.rows("parent_daily_metrics")[0]["coverage_report"]["red_flags"]


@pytest.mark.parametrize("words", ["Mild knee pain", "Trouble sleeping", "Missed her grandson",
                                   "Knee pain.", "No dizziness"])
def test_r24_an_unknown_concern_is_not_an_emergency(words):
    from app.services.metrics_service import assess, build_coverage
    report = shown(summary="Asha asked about the day.", concerns=[words])
    assert report.concerns and assess(build_coverage(report))["risk_level"] == "medium"
    assert "Urgent" not in report.summary


@pytest.mark.parametrize("text", ["She took a walk this morning and was cheerful.",
                                  "She took two hours to fall asleep.", "Her son took her to the market."])
def test_r24_an_ordinary_action_is_not_a_medicine(text):
    report = HealthReport(summary=text)
    assert post_call._medicines_left_out(report, {}) == report


async def test_r24_precaution_is_not_an_emergency_report(backend, llm, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, precaution=True, dynamic_reschedule=RESCHEDULE)
    assert log["status"] == "completed" and "Emergency reported" not in log["summary"]
    assert "precaution" in log["summary"] and "dynamic_reschedule" not in log["extracted_data"]


def test_sleep_or_a_planned_visit_does_not_infer_an_emergency():
    note = shown(summary="She fell asleep after her hospital visit.", sleep_score=4)
    assert not note.concerns and "Sleep: good" in note.summary


@pytest.mark.parametrize("symptom", [
    "was short of breath", "had difficulty breathing", "reported sudden weakness in her left arm", "fainted",
])
async def test_r25_summary_signal_survives_without_concern(backend, llm, add_parent, add_log, symptom):
    parent = add_parent(takes_medications=True)
    log = add_log(parent, status="in-progress")
    llm.summary = f"She {symptom} this morning."
    await finalize(parent, log)
    assert call_notes.URGENT in log["summary"]
    assert log["extracted_data"]["vitality_score"] < 100


@pytest.mark.parametrize("text", ["She denies any chest pain.", "She has no complaints of chest pain.",
                                  "She has had no chest pain or trouble breathing."])
def test_r25_denial_does_not_turn_into_an_urgent_alert(text):
    assert call_notes.URGENT not in shown(summary=text, concerns=[text]).summary


async def test_r25_retry_does_not_erase_the_first_urgent_signal(backend, llm, add_parent, add_log, monkeypatch):
    parent = add_parent(takes_medications=True)
    log = add_log(parent, status="in-progress")
    reports = iter([llm.model_copy(update={"summary": "She has chest pain this morning."}),
                    llm.model_copy(update={"concerns": ["mild knee pain"]})])

    async def reader(*args):
        return next(reports)

    monkeypatch.setattr(summarize, "generate_json", reader)
    await finalize(parent, log)
    assert call_notes.URGENT in log["summary"] and "mild knee pain" in log["summary"]


async def test_r25_tool_alone_protects_the_note(backend, llm, add_parent, add_log):
    parent = add_parent(takes_medications=False)
    log = add_log(parent, status="in-progress")
    llm.summary, llm.concerns = "She took her calcium this morning.", ["Calcium twice this morning"]
    await finalize(parent, log, transcript="User: मैंने कैल्शियम ले लिया।",
                   accepted_metrics={"meds": {"status": "confirmed", "details": "calcium"}})
    assert log["summary"].endswith(call_notes.UNVERIFIED)
    assert "calcium" not in str(log["extracted_data"]).lower()
    assert "calcium" not in backend.db.rows("parent_dynamic_memory")[0]["rolling_short_term_context"].lower()


@pytest.mark.parametrize("failure_first", [True, False])
async def test_r25_emergency_wins_in_either_order(backend, queue, add_parent, add_log, monkeypatch, failure_first):
    import json
    from app.schemas import RetryCallRequest
    from app.services.provider_status import handle_status_callback

    async def offline(*args, **kwargs):
        raise LLMUnavailable("offline")

    monkeypatch.setattr(post_call, "summarize_transcript", offline)
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    body = json.dumps({"status": "failed", "parent_id": parent["id"], "log_id": log["id"]}).encode()
    if failure_first:
        await handle_status_callback(body)
    await finalize(parent, log, emergency=True, assistant_failed=True)
    if not failure_first:
        await handle_status_callback(body)
    assert log["status"] == "completed" and not log.get("next_retry_at")
    assert call_notes.EMERGENCY in log["extracted_data"]["concerns"]
    if queue:
        result = await call_workers.execute_retry(RetryCallRequest(
            parent_id=parent["id"], attempt_number=2, failed_call_id=log["id"]))
        assert result["status"] == "cancelled" and not backend.dialer.calls


@pytest.mark.parametrize("attempt", [1, 5])
async def test_r25_emergency_during_failure_follow_up(backend, llm, add_parent, add_log, monkeypatch, attempt):
    from app.services import call_manager

    parent = add_parent()
    log = add_log(parent, status="failed", attempt_count=attempt)

    async def interleave(*args):
        await finalize(parent, log, emergency=True)
        return False

    monkeypatch.setattr(call_manager, "_broke_down_earlier", interleave)
    await call_manager.process_call_result(parent["id"], "failed", log["id"], attempt)
    assert not log.get("next_retry_at")
    assert call_notes.EMERGENCY in log["summary"]


@pytest.mark.parametrize("retry", [False, True])
async def test_r26_urgent_without_medicine_or_concern(backend, llm, add_parent, add_log, monkeypatch, retry):
    parent = add_parent(takes_medications=retry)
    log = add_log(parent, status="in-progress")
    reports = iter(["She reported dizziness today.", "She has difficulty breathing and dizziness."]
                   if retry else ["She was short of breath this morning."])

    async def reader(*args):
        return llm.model_copy(update={"summary": next(reports)})

    monkeypatch.setattr(summarize, "generate_json", reader)
    await finalize(parent, log)
    note = log["extracted_data"]
    assert call_notes.URGENT in note["concerns"] and note["vitality_score"] < 100


@pytest.mark.parametrize("text, urgent", [
    ("She denied chest pain, shortness of breath, or fainting.", False),
    ("She denied chest pain, difficulty breathing or dizziness.", False),
    ("She reports no fever, chest pain or trouble breathing.", False),
    ("She denied chest pain and collapsed.", True),
    ("She denied chest pain but then she fainted.", True),
    ("She had chest pain but denied trouble breathing.", True),
])
def test_r26_clause_polarity(text, urgent):
    assert post_call.urgent_signal(text) is urgent


@pytest.mark.parametrize("answer", ["forgot it", "refused it", "will take it later", "took it"])
async def test_r26_concern_retry_keeps_dose_evidence(backend, llm, monkeypatch, answer):
    first = ExtractedReport(summary="She took her calcium and has knee pain.",
                            medicines=[{"name": "Telma", "dose": "breakfast", "answer": answer}])
    reports = iter([first, llm.model_copy(update={"summary": first.summary, "concerns": ["knee pain"]})])

    async def reader(*args):
        return next(reports)

    monkeypatch.setattr(summarize, "generate_json", reader)
    report = await summarize.summarize_transcript(TRANSCRIPT, parent_name="Asha", child_name="",
                                                   medical_context="", accepted_metrics={})
    assert report.concerns == ["knee pain"] and report.medicine_answers
    protected = post_call._medicines_left_out(report, {})
    assert "calcium" not in protected.summary and protected.summary.endswith(call_notes.UNVERIFIED)
    settled = doses.settle(report, NOON, MORNING_PARENT["reminders"], [],
                           responded=[doses.Dose("Telma", "breakfast", NOON.date())])
    assert settled.medicine_answers[0].answer == (doses.NOT_VERIFIED if answer == "took it" else answer)


@pytest.mark.parametrize("status", ["failed", "in-progress", "completed", "processing"])
async def test_r26_mismatched_parent_never_writes(backend, llm, add_parent, add_log, status):
    parent, other = add_parent(), add_parent()
    log = add_log(other, status=status, transcript="original")
    def snapshot():
        return {table: [dict(row) for row in backend.db.rows(table)]
                for table in ("parents", "call_logs", "parent_dynamic_memory", "parent_daily_metrics")}

    before = snapshot()
    await finalize(parent, log, emergency=True)
    await finalize(parent, log, accepted_metrics=ATE)
    assert snapshot() == before


async def test_r26_retry_obsolete_after_insert(backend, queue, llm, add_parent, add_log, monkeypatch):
    from app.schemas import RetryCallRequest

    parent = add_parent()
    log = add_log(parent, status="failed")
    insert = call_workers._insert_automated_log

    async def interleave(*args):
        result = await insert(*args)
        await finalize(parent, log, emergency=True)
        return result

    monkeypatch.setattr(call_workers, "_insert_automated_log", interleave)
    request = RetryCallRequest(parent_id=parent["id"], attempt_number=2, failed_call_id=log["id"])
    for _ in range(2):
        assert (await call_workers.execute_retry(request))["status"] == "cancelled"
    assert not backend.dialer.calls and not queue
    assert sorted(row["status"] for row in backend.db.rows("call_logs")) == ["completed", "failed"]


async def test_r26_abort_wrong_parent(backend, queue, add_parent, add_log):
    log = add_log(add_parent(), status="in-progress")
    before = dict(log)
    await post_call.abort_call(log["id"], add_parent()["id"], "wrong owner")
    assert dict(log) == before and not queue


async def test_r26_uncertain_reader_needs_follow_up(backend, llm, add_parent, add_log):
    parent = add_parent(takes_medications=False)
    log = add_log(parent, status="in-progress")
    llm.summary = "She was unsure whether she had chest pain."
    await finalize(parent, log)
    assert call_notes.FOLLOW_UP in log["summary"] and call_notes.URGENT not in log["summary"]


async def test_r26_second_reader_negative_and_first_facts_survive(backend, llm, monkeypatch):
    retry = ExtractedReport(summary="She was feeling better today.",
                            medicines=[{"name": "Telma", "dose": "breakfast", "answer": "refused it"}])
    reports = iter([llm.model_copy(update={"summary": "She had knee pain after breakfast."}), retry])

    async def reader(*args):
        return next(reports)

    monkeypatch.setattr(summarize, "generate_json", reader)
    report = await summarize.summarize_transcript(TRANSCRIPT, parent_name="Asha", child_name="",
                                                   medical_context="", accepted_metrics={})
    assert report.breakfast_items == ["poha"] and report.medicine_status == "missed"
    assert report.medicine_answers[0].answer == "refused it"


async def test_r26_no_plan_retry_protects_every_copy(backend, llm, add_parent, add_log, monkeypatch):
    parent = add_parent(takes_medications=False)
    log = add_log(parent, status="in-progress")
    first = ExtractedReport(summary="She took her calcium and has knee pain.",
                            medicines=[{"name": "Calcium", "answer": "took it"}])
    reports = iter([first, llm.model_copy(update={"concerns": ["knee pain"]})])

    async def reader(*args):
        return next(reports)

    monkeypatch.setattr(summarize, "generate_json", reader)
    await finalize(parent, log)
    note = log["extracted_data"]
    assert not note["medicines_taken"] and note["medicine_status"] != "taken"
    memory = backend.db.rows("parent_dynamic_memory")[0]["rolling_short_term_context"]
    for text in (log["summary"], memory, call_notes._translated(log, ["She took it.", "knee pain"])[0]):
        assert "knee pain" in text and "calcium" not in text.lower() and text.endswith(call_notes.UNVERIFIED)


@pytest.mark.parametrize("missed", [0, 1])
@pytest.mark.parametrize("retry", [False, True])
async def test_r27_dated_readings(backend, add_parent, add_log, llm, monkeypatch, missed, retry):
    from app.services.metrics_service import process_call_report

    parent = add_parent(takes_medications=True, timezone="UTC")
    days = ["2027-01-04", "2027-01-05"]
    occurrences = [doses.Dose("Amlodipine", "breakfast", datetime.fromisoformat(day).date()) for day in days]
    unanswered = occurrences[0].answer(doses.NO_ANSWER)
    await process_call_report(parent, HealthReport(medicine_answers=[unanswered]),
                              datetime.fromisoformat(days[0] + "T12:00:00+00:00"))
    context = {**parent, "reminders": [{**MORNING_PARENT["reminders"][0], "title": "Amlodipine"}],
               "doses_asked": [{**unanswered, "asked_on": days[:1]}]}
    log = add_log(parent, status="in-progress", created_at=days[1] + "T12:00:00+00:00")
    reads = []

    async def reader(*args):
        reads.append(1)
        return ExtractedReport(summary="She has knee pain this morning.",
                               concerns=[] if retry and len(reads) == 1 else ["knee pain"],
                               medicines=[{"name": d.name, "dose": d.meal,
                                           "answer": "forgot it" if i == missed else "took it"}
                                          for i, d in enumerate(occurrences)])

    monkeypatch.setattr(summarize, "generate_json", reader)
    await finalize(context, log, responded=occurrences)
    assert len(reads) == 1 + retry
    note = log["extracted_data"]
    expected = {day: "forgot it" if i == missed else doses.NOT_VERIFIED for i, day in enumerate(days)}
    assert {a["day"]: a["answer"] for a in note["medicine_answers"]} == expected
    assert not note["medicines_taken"] and "knee pain" in log["summary"]
    rows = sorted(backend.db.rows("parent_daily_metrics"), key=lambda row: row["date"])
    assert [r["date"] for r in rows] == days
    assert [r["medication_score"] for r in rows] == ([0, None] if missed == 0 else [None, 0])
    assert [r["vitality_score"] for r in rows] == ([70, 95] if missed == 0 else [100, 65])
    for row in rows:
        assert row["raw_report"]["medicine_answers"][0]["answer"] == expected[row["date"]]


@pytest.mark.parametrize("sentence, urgent", [
    ("She reports no chest pain, dizziness or shortness of breath.", False),
    ("She reports no chest pain, dizziness, or shortness of breath.", False),
    ("She denies fever or chest pain.", False),
    ("She has no fever or trouble breathing.", False),
    ("She denies dizziness, fever and chest pain.", False),
    ("She denied chest pain, but reported shortness of breath.", True),
    ("She denied fever and collapsed.", True),
    ("She denied fever, then reported chest pain.", True),
])
async def test_r27_saved_urgency(backend, add_parent, add_log, llm, sentence, urgent):
    parent = add_parent(takes_medications=False)
    log = add_log(parent, status="in-progress")
    llm.summary = sentence
    await finalize(parent, log)
    row, = backend.db.rows("parent_daily_metrics")
    assert (call_notes.URGENT in log["extracted_data"]["concerns"]) is urgent
    assert (row["coverage_report"]["risk_level"] == "high") is urgent
    assert row["vitality_score"] == (95 if urgent else 100)


@pytest.mark.parametrize("emergency", [True, False])
async def test_r27_retry_during_allowance(backend, queue, llm, add_parent, add_log, monkeypatch, emergency):
    from app.schemas import RetryCallRequest
    from app.services import call_manager

    parent = add_parent()
    log = add_log(parent, status="failed")
    count = call_manager.calls_in_last_day
    checked = []

    async def interleave(user_id):
        allowance = await count(user_id)
        checked.append(allowance)
        if emergency:
            await finalize(parent, log, emergency=True)
            assert not backend.dialer.calls and log["status"] == "completed"
        return allowance

    monkeypatch.setattr(call_manager, "calls_in_last_day", interleave)
    request = RetryCallRequest(parent_id=parent["id"], attempt_number=2, failed_call_id=log["id"])
    result = await call_workers.execute_retry(request)
    assert checked and result["status"] == ("cancelled" if emergency else "success")
    if emergency:
        assert (await call_workers.execute_retry(request))["status"] == "cancelled"
        assert call_notes.EMERGENCY in log["summary"]
        assert sorted(r["status"] for r in backend.db.rows("call_logs")) == ["completed", "failed"]
    assert len(backend.dialer.calls) == len(queue) == (0 if emergency else 1)


@pytest.mark.parametrize("first,second,missed", [
    ("FT", "F", 0), ("F", "FT", 0), ("TF", "F", 1), ("F", "TF", 1),
    ("FT", "TF", None), ("TF", "FT", None), ("F", "F", None),
])
async def test_r28_occurrences(backend, add_parent, add_log, llm, monkeypatch, first, second, missed):
    from app.services.metrics_service import process_call_report

    parent = add_parent(takes_medications=True, timezone="UTC")
    days = ["2027-01-04", "2027-01-05"]
    course = [doses.Dose("Amlodipine", "breakfast", datetime.fromisoformat(day).date()) for day in days]
    unanswered = course[0].answer(doses.NO_ANSWER)
    await process_call_report(parent, HealthReport(medicine_answers=[unanswered]),
                              datetime.fromisoformat(days[0] + "T12:00:00+00:00"))
    context = {**parent, "reminders": [{**MORNING_PARENT["reminders"][0], "title": "Amlodipine"}],
               "doses_asked": [{**unanswered, "asked_on": days[:1]}]}
    log = add_log(parent, status="in-progress", created_at=days[1] + "T12:00:00+00:00")
    readings = iter([(first, []), (second, ["knee pain"])])

    async def reader(*args):
        sequence, concerns = next(readings)
        return ExtractedReport(summary="She has knee pain this morning.", concerns=concerns,
                               medicines=[{"name": "Amlodipine", "dose": "breakfast",
                                           "answer": "forgot it" if code == "F" else "took it"}
                                          for code in sequence])

    monkeypatch.setattr(summarize, "generate_json", reader)
    await finalize(context, log, responded=course)
    note = log["extracted_data"]
    expected = {day: "forgot it" if i == missed else doses.NOT_VERIFIED for i, day in enumerate(days)}
    assert {a["day"]: a["answer"] for a in note["medicine_answers"]} == expected
    assert len(note["medicine_answers"]) == 2 and not note["medicines_taken"]
    assert "knee pain" in log["summary"] and call_notes.FOLLOW_UP in log["summary"]
    assert log["summary"].endswith(call_notes.UNVERIFIED)
    rows = sorted(backend.db.rows("parent_daily_metrics"), key=lambda r: r["date"])
    assert [r["date"] for r in rows] == days
    for i, row in enumerate(rows):
        assert row["medication_score"] == (0 if i == missed else None)
        assert row["raw_report"]["medicine_answers"][0]["answer"] == expected[row["date"]]
        assert row["vitality_score"] == 100 - 30 * (i == missed) - 10 * i


@pytest.mark.parametrize("sentence,level", [
    ("She had no fever and shortness of breath continued throughout the night.", "high"),
    ("She had no fever and chest pain worsened overnight.", "high"),
    ("She had no fever and chest pain was getting worse.", "high"),
    ("She had no fever and shortness of breath remained unclear.", "medium"),
    ("She had no fever or trouble breathing.", "none"),
    ("She had no fever but shortness of breath continued throughout the night.", "high"),
])
async def test_r28_predicate(backend, add_parent, add_log, llm, sentence, level):
    parent = add_parent(takes_medications=True)
    log = add_log(parent, status="in-progress")
    llm.summary = sentence
    await finalize(parent, log)
    row, = backend.db.rows("parent_daily_metrics")
    if level == "none":
        assert not log["extracted_data"]["concerns"] and row["vitality_score"] == 100
    else:
        warning = call_notes.URGENT if level == "high" else call_notes.FOLLOW_UP
        assert warning in log["summary"] and warning in row["raw_report"]["concerns"]
        assert row["coverage_report"]["risk_level"] == level and row["vitality_score"] < 100


@pytest.mark.parametrize("sentence,level", [
    ("No fever or trouble breathing was reported.", "none"),
    ("No fever or shortness of breath reported.", "none"),
    ("No fever, dizziness, or shortness of breath has been reported.", "none"),
    ("No fever or trouble breathing was noted overnight.", "none"),
    ("Fever and shortness of breath were not reported.", "none"),
    ("She did not report trouble breathing.", "none"),
    ("She had no fever and shortness of breath continued throughout the night.", "high"),
    ("She had no fever and chest pain worsened overnight.", "high"),
    ("She denied fever but reported shortness of breath.", "high"),
    ("No fever and trouble breathing was getting worse.", "high"),
    ("No fever and trouble breathing was possibly reported.", "medium"),
    ("No fever and shortness of breath was discussed.", "medium"),
    ("She had no tea and read the newspaper.", "none"),
])
async def test_r29_reporting_scope(backend, add_parent, add_log, llm, sentence, level):
    parent = add_parent(takes_medications=True)
    log = add_log(parent, status="in-progress")
    llm.summary = sentence
    await finalize(parent, log)
    row, = backend.db.rows("parent_daily_metrics")
    saved = log["extracted_data"]["concerns"]
    assert saved == row["raw_report"]["concerns"]
    assert not log["extracted_data"]["medicines_taken"]
    if level == "none":
        assert not saved and row["vitality_score"] == 100
        assert call_notes.URGENT not in log["summary"]
    else:
        warning = call_notes.URGENT if level == "high" else call_notes.FOLLOW_UP
        assert warning in saved and warning in log["summary"]
        assert row["coverage_report"]["risk_level"] == level and row["vitality_score"] < 100


@pytest.mark.parametrize("sentence,level", [
    ("She denied fever, and shortness of breath was reported to be worsening.", "high"),
    ("She did not report fever or chest pain.", "none"),
    ("She did not report chest pain or fever.", "none"),
    ("She denied fever and shortness of breath was reported to be worsening. She did not report knee pain.", "high"),
    ("Severe dizziness and fever were not reported.", "none"),
    ("She denied fever and chest pain was reported to be worsening. Later she was unsure about trouble breathing.", "high"),
    ("Shortness of breath and fever were not reported.", "none"),
    ("She did not report fever or trouble breathing.", "none"),
    ("No chest pain or fever was reported.", "none"),
    ("Fever and shortness of breath were not reported.", "none"),
    ("No fever or trouble breathing was reported.", "none"),
    ("No chest pain or fever was reported. She had knee pain.", "medium"),
    ("She had knee pain, but no chest pain or fever was reported.", "medium"),
    ("No fever or chest pain was reported.", "none"),
    ("She did not report trouble breathing or fever.", "none"),
    ("Shortness of breath, dizziness, and fever were not reported.", "none"),
    ("She denied fever and chest pain was reported to have worsened.", "high"),
    ("She denied fever and trouble breathing was reported to be unclear.", "medium"),
    ("She denied fever and trouble breathing was reported overnight.", "none"),
    ("Shortness of breath and fever were reported.", "high"),
    ("She did not report fever but shortness of breath continued.", "high"),
])
async def test_r30_reporting_scope(backend, add_parent, add_log, llm, sentence, level):
    parent = add_parent(takes_medications=True)
    log = add_log(parent, status="in-progress")
    llm.summary = sentence
    await finalize(parent, log)
    row, = backend.db.rows("parent_daily_metrics")
    saved = log["extracted_data"]["concerns"]
    assert saved == row["raw_report"]["concerns"]
    assert not log["extracted_data"]["medicines_taken"]
    if level == "none":
        assert not saved and row["vitality_score"] == 100
        assert call_notes.URGENT not in log["summary"]
    else:
        warning = call_notes.URGENT if level == "high" else call_notes.FOLLOW_UP
        assert warning in saved and warning in log["summary"]
        assert row["coverage_report"]["risk_level"] == level and row["vitality_score"] == 95


def _reporting_cases():
    import json
    from pathlib import Path

    return json.loads((Path(__file__).parent / "fixtures/urgency.json").read_text()).items()


@pytest.mark.parametrize("sentence,level", _reporting_cases())
async def test_r31_reporting_scope(backend, add_parent, add_log, llm, sentence, level):
    parent = add_parent(takes_medications=True)
    log = add_log(parent, status="in-progress")
    llm.summary = sentence
    await finalize(parent, log)
    row, = backend.db.rows("parent_daily_metrics")
    concerns = {"none": [], "medium": [call_notes.FOLLOW_UP], "high": [call_notes.URGENT]}[level]
    worries = f" Worries: {concerns[0]}." if concerns else ""
    summary = f"Asha spoke with Asha.{worries} Breakfast: poha. {call_notes.UNVERIFIED}"
    assert log["summary"] == summary
    for record in (log["extracted_data"], row["raw_report"]):
        assert record["concerns"] == concerns
        assert not record["medicines_taken"]
        assert record["medicine_status"] == "unknown"
    assert log["extracted_data"]["summary"] == summary
    assert row["coverage_report"]["red_flags"] == concerns
    assert row["coverage_report"]["risk_level"] == ("unknown" if not concerns else level)
    assert row["vitality_score"] == (95 if concerns else 100)
    assert row["medication_score"] is None
