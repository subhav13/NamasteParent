import pytest
from fake_supabase import api_error

from app.services import memory_service, post_call, summarize
from app.services.llm_json import LLMUnavailable
from app.services.summarize import HealthSummarySchema

TRANSCRIPT = "Assistant: Namaste\nUser: haan maine nashta kar liya hai"
RESCHEDULE = {"delay_minutes": 30, "reason": "busy", "rescheduled_at": "x", "scheduled_for": "y"}


@pytest.fixture
def llm(monkeypatch):
    report = HealthSummarySchema(
        summary="Asha had breakfast.", mood="Good", mood_score=4, breakfast_items=["poha"]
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
    assert log["summary"] == "Asha had breakfast."
    assert log["extracted_data"]["medicine_status"] == "taken"
    assert parent["next_call_at"] and parent["call_count"] == 1
    assert backend.db.rows("parent_daily_metrics")[0]["vitality_score"] == 100
    memory = backend.db.rows("parent_dynamic_memory")[0]
    assert (memory["call_count"], memory["rolling_short_term_context"]) == (1, "Asha had poha.")
    assert parent["allow_audio_recording"] is None
    assert queue == []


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
    backend.db.fail(table, op, api_error("XX000"), times=times)
    await finalize(parent, log)
    assert (log["status"], log["summary"]) == ("completed", "Asha had breakfast.")
    assert parent["call_count"] == 1 and queue == []


@pytest.mark.asyncio
async def test_a_write_that_landed_but_reported_an_error(backend, queue, llm, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    backend.db.lose_response("call_logs", "update", api_error("XX000"))  # the claim
    await finalize(parent, log)
    assert (log["status"], log["summary"]) == ("completed", "Asha had breakfast.")
    assert queue == []


@pytest.mark.asyncio
async def test_failing_to_save_never_rings_the_parent_again(backend, queue, llm, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    backend.db.fail("parents", "select", api_error("XX000"), times=99)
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
            raise api_error("XX000")
        return await real(*args, **kwargs)

    monkeypatch.setattr(post_call, "fail_call_once", fail_once)
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await finalize(parent, log, dynamic_reschedule=RESCHEDULE)
    assert log["status"] == "failed"
    assert [t.path for t in queue] == ["/api/calls/execute-busy-callback"]
