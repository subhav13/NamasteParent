import json

import httpx
import pytest
from pydantic import BaseModel

from app.schemas import HealthReport
from app.services import llm_json
from app.services.metrics_service import assess, build_coverage, merge_reports, vitality_score
from app.services.summarize import (
    ExtractedReport,
    HealthSummarySchema,
    apply_accepted_metrics,
    summarize_transcript,
    to_report,
)
from app.services.task_queue import enqueue
from config import settings

NOTE = "Sunita slept well. She has knee pain."


class Answer(BaseModel):
    value: str
    aside: str = "none"


@pytest.fixture
def sarvam(monkeypatch):
    """Serve queued (status, content) replies and record the requests."""
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    requests, replies = [], []
    real = httpx.AsyncClient

    def handler(request):
        requests.append(request)
        status, content = replies.pop(0)
        return httpx.Response(status, json={"choices": [{"message": {"content": content}}]})

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        llm_json.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw)
    )
    return requests, replies


@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    used = []

    async def answer(system, prompt, schema):
        used.append(prompt)
        return schema(value="gemini")

    monkeypatch.setattr(llm_json, "_gemini", answer)
    return used


@pytest.mark.asyncio
async def test_sarvam_request_shape(sarvam):
    requests, replies = sarvam
    replies.append((200, '{"value": "ok"}'))
    assert (await llm_json.generate_json("system", "prompt", Answer)).value == "ok"
    request = requests[0]
    assert str(request.url) == "https://api.sarvam.ai/v2/chat/completions"
    assert request.headers["api-subscription-key"] == "test-key"
    body = json.loads(request.content)
    assert body["model"] == "sarvam-105b"
    assert (body["max_tokens"], body["reasoning_effort"], body["temperature"]) == (
        4096,
        "low",
        0.2,
    )
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "Answer",
            "strict": True,
            "schema": {
                "title": "Answer",
                "type": "object",
                "properties": {
                    "value": {"title": "Value", "type": "string"},
                    "aside": {"title": "Aside", "type": "string"},
                },
                "required": ["value", "aside"],  # though it has a default
                "additionalProperties": False,
            },
        },
    }


@pytest.mark.asyncio
async def test_the_report_may_not_leave_anything_out(sarvam):
    """Left optional, live replies skipped the parent's pain or the whole summary."""
    requests, replies = sarvam
    empty = {"summary": "", "medicines": []}
    full = {**empty, "summary": NOTE, "concerns": ["knee pain"]}
    replies.extend([(200, json.dumps(empty)), (200, json.dumps(full))])
    report = await summarize_transcript(
        "User: knee pain",
        parent_name="Sunita",
        child_name="Ravi",
        medical_context="",
        accepted_metrics={},
    )
    assert report.summary == NOTE and len(requests) == 2  # the empty one was tried again
    schema = json.loads(requests[0].content)["response_format"]["json_schema"]["schema"]
    assert schema["required"] == list(ExtractedReport.model_fields)
    assert "concerns" in schema["required"] and schema["properties"]["summary"]["minLength"] == 20
    assert '"default"' not in json.dumps(schema)
    assert {"mood_grade", "sleep_grade"} <= set(schema["required"])


GRADES = {"mood_grade": "good", "sleep_grade": "not mentioned"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "foreign",
    [
        "Sunita जी ठीक आहेत आणि रात्री चांगली झोप घेतली.",
        "Sunita ji aaj bahut khush hain aur subah apni poti se phone par baat ki.",
    ],
)
async def test_a_note_in_the_call_language_is_tried_again(sarvam, foreign):
    """Seen in live calls: the family may not read it, and it is then translated as if it were
    English."""
    requests, replies = sarvam
    english = "Sunita जी slept well. She is fine."
    replies += [
        (200, json.dumps({"summary": s, "medicines": [], **GRADES})) for s in (foreign, english)
    ]
    report = await summarize_transcript(
        "User: ठीक आहे",
        parent_name="Sunita",
        child_name="",
        medical_context="",
        accepted_metrics={},
        language="mr-IN",
    )
    assert report.summary == english and len(requests) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "summary,second,calls,concerns",
    [
        ("Sunita says her knee hurts.", ["knee pain"], 2, ["knee pain"]),
        ("Sunita says she has no pain.", [], 2, []),
        ("Sunita says her knee hurts.", None, 2, []),
        ("Sunita slept well and ate poha.", ["unused"], 1, []),
    ],
)
async def test_pain_left_out_of_the_worries_is_asked_for_again(sarvam, summary, second, calls, concerns):
    """Seen in live calls: the summary named the pain and the list the family is warned from was
    empty. A failed second try must not lose the note."""
    requests, replies = sarvam
    first = {"summary": summary, "medicines": [], "concerns": [], **GRADES}
    replies.append((200, json.dumps(first)))
    if second is None:
        replies.append((402, ""))  # out of credit: not tried a second time
    else:
        replies.append((200, json.dumps(first | {"concerns": second})))
    report = await summarize_transcript(
        "User: my knee",
        parent_name="Sunita",
        child_name="",
        medical_context="",
        accepted_metrics={},
    )
    assert (report.summary, report.concerns, len(requests)) == (summary, concerns, calls)


def test_scores_come_from_words():
    """Asked for numbers, live replies left both at 0 in 6 calls of 7, and once said 7 of 5."""
    assert not {"mood_score", "sleep_score"} & set(ExtractedReport.model_fields)
    found = ExtractedReport(
        summary=NOTE, medicines=[], mood_grade="very good", sleep_grade="very poor"
    )
    report = to_report(found)
    assert (report.mood_score, report.sleep_score) == (5, 1)
    report = to_report(ExtractedReport(summary=NOTE, medicines=[], **GRADES))
    assert (report.mood_score, report.sleep_score) == (4, 0)


def test_a_medicine_mentioned_twice_is_counted_once():
    medicines = [
        {"name": "BP tablet", "answer": "will take it later"},
        {"name": "BP tablet", "answer": "took it"},
    ]
    report = to_report(ExtractedReport(summary=NOTE, medicines=medicines, **GRADES))
    assert (report.medicines_taken, report.medicines_pending) == (["BP tablet"], [])
    assert report.medicine_status == "taken"


@pytest.mark.parametrize("name", ["", "   "])
def test_an_answer_about_no_named_medicine_is_left_out(name):
    """A blank name once took the dashboard down: there is no dose to match it to."""
    medicines = [{"name": name, "answer": "forgot it"}, {"name": " Iron ", "answer": "took it"}]
    report = to_report(ExtractedReport(summary=NOTE, medicines=medicines, **GRADES))
    assert [answer.name for answer in report.medicine_answers] == ["Iron"]
    assert (report.medicines_taken, report.medicines_pending) == (["Iron"], [])


@pytest.mark.parametrize("order", [1, -1])
def test_a_forgotten_dose_is_not_hidden_by_a_taken_one(order):
    medicines = [
        {"name": "Metformin", "dose": "dinner", "answer": "forgot it"},
        {"name": "Metformin", "dose": "breakfast", "answer": "took it"},
    ][::order]
    report = to_report(ExtractedReport(summary=NOTE, medicines=medicines, **GRADES))
    assert (report.medicines_taken, report.medicines_pending) == ([], ["Metformin"])
    assert report.medicine_status == "partial"
    # On its own day it stays that way, and a later call that hears "took it" clears it.
    assert merge_reports({"mood": "fine"}, report).medicine_status == "partial"
    later = merge_reports(report.model_dump(), HealthReport(medicines_taken=["Metformin"]))
    assert (later.medicine_status, later.medicines_pending) == ("taken", [])


def test_the_newer_call_wins_about_a_medicine():
    morning = {"medicine_status": "taken", "medicines_taken": ["Metformin"]}
    evening = HealthReport(medicine_status="pending", medicines_pending=["metformin"])
    merged = merge_reports(morning, evening)
    assert (merged.medicine_status, merged.medicines_taken) == ("pending", [])
    assert merged.medicines_pending == ["metformin"]


@pytest.mark.parametrize(
    "answers,status,taken,pending",
    [
        ([], "unknown", [], []),
        (["took it", "took it"], "taken", ["m0", "m1"], []),
        (["took it", "forgot it"], "partial", ["m0"], ["m1"]),
        (["took it", "refused it"], "partial", ["m0"], []),
        (["forgot it", "will take it later"], "missed", [], ["m0", "m1"]),
        (["forgot it"], "missed", [], ["m0"]),
        (["will take it later"], "pending", [], ["m0"]),
        (["refused it"], "missed", [], []),
    ],
)
def test_medicine_fields_follow_from_each_answer(answers, status, taken, pending):
    medicines = [{"name": f"m{i}", "answer": answer} for i, answer in enumerate(answers)]
    report = to_report(ExtractedReport(summary=NOTE, medicines=medicines))
    assert report.medicine_status == status
    assert (report.medicines_taken, report.medicines_pending) == (taken, pending)


def test_blank_answers_keep_their_defaults():
    report = to_report(
        ExtractedReport(
            summary=NOTE, medicines=[], mood="", sleep="unknown", fluid_intake_mentioned=" "
        )
    )
    assert report == HealthSummarySchema(summary=NOTE)


@pytest.mark.parametrize("first,calls", [((500, ""), 2), ((200, "not json"), 2), ((402, ""), 1),
                                         ((403, ""), 1)])
@pytest.mark.asyncio
async def test_retry_then_gemini(sarvam, gemini, first, calls):
    requests, replies = sarvam
    replies.extend([first, first])
    assert (await llm_json.generate_json("s", "p", Answer)).value == "gemini"
    assert len(requests) == calls and gemini == ["p"]


@pytest.mark.asyncio
async def test_unavailable_without_keys():
    with pytest.raises(llm_json.LLMUnavailable):
        await llm_json.generate_json("s", "p", Answer)


def test_confirmed_answers_fill_only_unknowns():
    report = HealthReport(mood="Tired", skipped_meals=["lunch"])
    confirmed = {"status": "confirmed", "details": "fine"}
    apply_accepted_metrics(
        report,
        {
            "breakfast": confirmed,
            "lunch": confirmed,
            "dinner": {"status": "skipped", "details": ""},
            "meds": confirmed,
            "mood": confirmed,
            "sleep": confirmed,
            "activity": {"status": "unavailable", "details": ""},
        },
    )
    assert report.breakfast_items == ["fine"] and report.lunch_items == []
    assert report.skipped_meals == ["lunch", "dinner"]
    # The live tool's word cannot say a dose was taken: only a closed yes to our question can.
    assert (report.medicine_status, report.mood, report.sleep) == ("unknown", "Tired", "fine")
    assert report.hydration_activity == "Unknown"


def test_metrics():
    report = HealthReport(
        medicine_status="missed", skipped_meals=["lunch"], concerns=["Fell near the door"]
    )
    assert vitality_score(report) == 55
    assert assess(build_coverage(report))["risk_level"] == "high"
    assert assess(build_coverage(HealthReport()))["risk_level"] == "unknown"

    morning = {"medicine_status": "pending", "medicines_pending": ["B12"], "mood_score": 4}
    merged = merge_reports(morning, HealthReport(medicines_taken=["b12"]))
    assert (merged.medicine_status, merged.medicines_pending, merged.mood_score) == (
        "taken",
        [],
        4,
    )


@pytest.mark.asyncio
async def test_cloud_tasks_enqueue(db, monkeypatch):
    from google.api_core.exceptions import AlreadyExists
    from google.cloud import tasks_v2

    created = []

    class Client:
        def queue_path(self, *parts):
            return "/".join(parts)

        def create_task(self, request):
            if created:
                raise AlreadyExists("exists")
            created.append(request["task"])

    monkeypatch.setattr(tasks_v2, "CloudTasksClient", Client)
    monkeypatch.setattr(settings, "SCHEDULER_BACKEND", "cloud_tasks")
    assert not await enqueue("/api/x", {}, 0)  # not configured
    monkeypatch.setattr(settings, "GCP_PROJECT_ID", "project")
    monkeypatch.setattr(settings, "SERVICE_ACCOUNT_EMAIL", "tasks@example.com")
    assert await enqueue("/api/x", {"a": 1}, 60, dedup_name="name")
    assert await enqueue("/api/x", {"a": 1}, 60, dedup_name="name")  # already queued
    task = created[0]
    assert task["name"].endswith("/tasks/name")
    assert task["http_request"]["url"] == "http://localhost:8001/api/x"
    assert task["http_request"]["oidc_token"]["audience"] == "http://localhost:8001"
    db.row("system_controls", "communications")["communications_stopped"] = True
    assert not await enqueue("/api/x", {}, 0)
