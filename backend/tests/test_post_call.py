from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlite_db import db_error

from app import database
from app.schemas import HealthReport
from app.services import call_workers, doses, memory_service, post_call, summarize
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
    assert log["summary"] == "Asha had a good breakfast."
    assert log["extracted_data"]["medicine_status"] == "unknown"  # no question of ours showed it
    assert parent["next_call_at"] and parent["call_count"] == 1
    assert backend.db.rows("parent_daily_metrics")[0]["vitality_score"] == 100
    memory = backend.db.rows("parent_dynamic_memory")[0]
    assert (memory["call_count"], memory["rolling_short_term_context"]) == (1, "Asha had poha.")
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
NEUTRAL = "Asha spoke with Sunita. What is known of the medicines is shown below."


def shown(verified=(), **written) -> HealthReport:
    return post_call._medicines_left_out(HealthReport(**written), MORNING_PARENT, NOON, verified)


@pytest.mark.parametrize("summary", [
    "Sunita was asked about her Telma. She took it this morning after breakfast.",
    "She slept well. She took it this morning after breakfast.",
    "She had poha and took everything on time.",
    "Her morning dose is done and she is cheerful.",
    "She is having everything exactly as prescribed.",
])
def test_an_unproven_claim_of_taking_never_reaches_the_family(summary):
    assert shown(summary=summary).summary == NEUTRAL


def test_a_note_that_does_not_speak_of_medicines_is_left_as_written():
    written = "Sunita had poha and slept well. Her grandson visited."
    assert shown(summary=written, sleep="Slept well").model_dump(include={"summary", "sleep"}) == {
        "summary": written, "sleep": "Slept well"}


def test_the_free_text_beside_the_summary_is_held_to_the_same_and_the_worries_stay():
    report = shown(summary="Sunita had poha.", hydration_activity="Took her Telma with water",
                   social_isolation_check="Takes a walk alone", concerns=["Forgot her BP tablet"],
                   mobility_issues=["knee pain"])
    assert (report.hydration_activity, report.social_isolation_check) == ("Unknown", None)
    assert report.concerns == ["Forgot her BP tablet"] and report.mobility_issues == ["knee pain"]


def test_once_every_dose_asked_about_is_proven_the_note_is_shown_as_written():
    _, asked = doses.to_call(MORNING_PARENT["reminders"], NOON, [])
    assert asked
    written = "She took her Telma this morning."
    assert shown(verified=asked, summary=written).summary == written
