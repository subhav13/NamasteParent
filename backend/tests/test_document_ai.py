"""Sarvam Document AI: the exact requests, every way it can fail, and what is never logged."""

import json
from email.parser import BytesParser

import httpx
import pytest

from app import database
from app.services import document_ai
from app.services.document_ai import BUSY, NOT_SET_UP, UNAVAILABLE, DocumentFailed
from config import settings

KEY = "test-document-key"
JOB = "job-private-1"
PDF = b"%PDF-1.7 a private prescription"
READ = {"medicines": [{"name": "Metformin"}]}

pytestmark = pytest.mark.asyncio


@pytest.fixture
def sarvam(monkeypatch):
    """Queued answers, each a (status, body) pair or an exception."""
    server = type("Server", (), {"requests": [], "answers": []})()
    server.requests, server.answers = [], []
    real = httpx.AsyncClient

    def handler(request):
        server.requests.append(request)
        answer = server.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        return httpx.Response(status, **({"text": body} if isinstance(body, str) else {"json": body}))

    monkeypatch.setattr(settings, "SARVAM_API_KEY", KEY)
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    return server


@pytest.fixture
def logs():
    seen = []
    sink = database.logger.add(seen.append, level="DEBUG")
    yield seen
    database.logger.remove(sink)


def parts(request) -> dict:
    """A multipart body as {field: (file name, type, value)}."""
    head = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
    message = BytesParser().parsebytes(head + request.content)
    return {
        p.get_param("name", header="content-disposition"): (
            p.get_filename(), p.get_content_type(), p.get_payload(decode=True)
        )
        for p in message.get_payload()
    }  # fmt: skip


def send(kind="prescription"):
    return document_ai.submit(PDF, "application/pdf", kind, "en-IN", "row-1")


async def test_the_request_that_submits_a_document(sarvam):
    sarvam.answers = [(201, {"job_id": JOB, "status": "pending"})]
    assert await send() == JOB
    [request] = sarvam.requests
    assert (request.method, str(request.url)) == (
        "POST", "https://api.sarvam.ai/doc-ai/v1/job/extract"
    )  # fmt: skip
    assert request.headers["api-subscription-key"] == KEY
    assert request.headers["idempotency-key"] == "row-1"
    assert "authorization" not in request.headers
    sent = parts(request)
    assert sent.pop("file") == ("document.pdf", "application/pdf", PDF)
    schema = json.loads(sent.pop("schema")[2])
    assert schema == document_ai.SCHEMAS["prescription"]
    assert {k: v[2] for k, v in sent.items()} == {
        "language": b"en-IN", "mode": b"basic", "auto_orient": b"true"
    }  # fmt: skip


@pytest.mark.parametrize("kind, rows", [("prescription", "medicines"), ("lab_report", "tests")])
async def test_the_schemas_follow_sarvams_rules_and_ask_for_no_identity(kind, rows):
    schema = document_ai.SCHEMAS[kind]

    def nodes(node):
        yield node
        for child in (*node.get("properties", {}).values(), *([node["items"]] if "items" in node else ())):
            yield from nodes(child)

    for node in nodes(schema):
        assert set(node) <= {"type", "properties", "items", "description"} and node["type"]
    assert schema["type"] == "object" and schema["properties"][rows]["type"] == "array"
    asked = json.dumps(schema).lower()
    assert not any(word in asked for word in ("patient", "address", "diagnosis", "registration"))


async def test_a_lost_answer_is_asked_for_again_with_the_same_key(sarvam):
    sarvam.answers = [httpx.ReadTimeout("slow"), (201, {"job_id": JOB})]
    assert await send() == JOB
    assert [r.headers["idempotency-key"] for r in sarvam.requests] == ["row-1", "row-1"]
    assert sarvam.requests[0].content != b"" and len(sarvam.requests) == 2


@pytest.mark.parametrize(
    "answers, message",
    [
        ([httpx.ConnectError("down"), httpx.ConnectError("down")], BUSY),
        ([(429, {})], BUSY),
        ([(500, {})], BUSY),
        ([(503, "<html>")], BUSY),
        ([(400, {"error": {"message": "secret detail"}})], UNAVAILABLE),
        ([(401, {})], UNAVAILABLE),
        ([(402, {})], UNAVAILABLE),
        ([(403, {})], UNAVAILABLE),
        ([(413, {})], UNAVAILABLE),
        ([(201, "not json")], BUSY),
        ([(201, {})], BUSY),
        ([(201, [])], BUSY),
    ],
)
async def test_every_failure_has_words_for_the_family(sarvam, answers, message):
    sent = len(answers)
    sarvam.answers = list(answers)
    with pytest.raises(DocumentFailed) as failure:
        await send()
    assert str(failure.value) == message and len(sarvam.requests) == sent


async def test_without_a_key_nothing_is_sent(sarvam, monkeypatch):
    monkeypatch.setattr(settings, "SARVAM_API_KEY", None)
    with pytest.raises(DocumentFailed, match=NOT_SET_UP):
        await send()
    assert not sarvam.requests


@pytest.mark.parametrize("status", ["pending", "running", "something-new"])
async def test_a_job_that_is_still_going_is_not_asked_for_results(sarvam, status):
    sarvam.answers = [(200, {"status": status})]
    assert (await document_ai.check(JOB)).status == "reading"
    [request] = sarvam.requests
    assert str(request.url) == f"https://api.sarvam.ai/doc-ai/v1/job/{JOB}/status"


@pytest.mark.parametrize("status", ["failed", "rejected"])
async def test_a_job_that_failed(sarvam, status):
    sarvam.answers = [(200, {"status": status, "documents": [{"error": {"code": "OCR_FAILED"}}]})]
    assert (await document_ai.check(JOB)).status == "failed"


@pytest.mark.parametrize("status, partial", [("completed", False), ("partially_completed", True)])
async def test_a_finished_job_returns_what_was_read(sarvam, status, partial):
    sarvam.answers = [(200, {"status": status}), (200, {"result": READ, "annotations": None})]
    reading = await document_ai.check(JOB)
    assert (reading.status, reading.partial, reading.result, reading.annotations) == (
        "done", partial, READ, {}
    )  # fmt: skip
    assert str(sarvam.requests[1].url).endswith(f"/job/{JOB}/results")


async def test_nothing_private_is_logged(sarvam, logs):
    sarvam.answers = [
        (201, {"job_id": JOB}),
        (200, {"status": "completed"}),
        (200, {"result": READ, "annotations": {}}),
        (400, {"error": {"message": "Metformin"}}),
        httpx.ReadTimeout("private prescription"),
        httpx.ReadTimeout("private prescription"),
        (200, {"status": "failed"}),
    ]
    await send()
    await document_ai.check(JOB)
    for _ in range(2):
        with pytest.raises(DocumentFailed):
            await send()
    await document_ai.check(JOB)
    text = "".join(map(str, logs))
    assert "[Documents]" in text
    assert not any(secret in text for secret in (KEY, JOB, "Metformin", "private"))
