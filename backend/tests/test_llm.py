import json

import httpx
import pytest
from pydantic import BaseModel

from app.schemas import HealthReport
from app.services import llm_json
from app.services.metrics_service import assess, build_coverage, merge_reports, vitality_score
from app.services.summarize import apply_accepted_metrics
from app.services.task_queue import enqueue
from config import settings


class Answer(BaseModel):
    value: str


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
        "json_schema": {"name": "Answer", "schema": Answer.model_json_schema()},
    }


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
    assert (report.medicine_status, report.mood, report.sleep) == ("taken", "Tired", "fine")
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
