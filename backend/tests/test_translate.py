"""Sarvam Translate: the request, every way it can fail, and the daily limit."""

import json
from datetime import UTC, datetime

import httpx
import pytest
from conftest import OTHER_USER_ID, USER_ID

from app import database
from app.services import sarvam_translate
from config import settings

SECRET_TEXT = "Have you taken the blue tablet?"
TRANSLATED = "क्या आपने नीली गोली ले ली?"
KEY = "test-translate-key"


@pytest.fixture
def sarvam(monkeypatch):
    """Stands in for the translate endpoint. Set `reply` to a response or an exception."""
    server = type("Server", (), {})()
    server.requests = []
    server.reply = httpx.Response(200, json={"request_id": "r", "translated_text": TRANSLATED})
    real = httpx.AsyncClient

    def handler(request):
        server.requests.append(request)
        if isinstance(server.reply, Exception):
            raise server.reply
        return server.reply

    monkeypatch.setattr(settings, "SARVAM_API_KEY", KEY)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs),
    )
    return server


@pytest.fixture
def logs():
    seen = []
    sink = database.logger.add(seen.append, level="DEBUG")
    yield seen
    database.logger.remove(sink)


def ask(client, text=SECRET_TEXT, source="en-IN", target="hi-IN"):
    body = {"text": text, "source_language": source, "target_language": target}
    return client.post("/api/translate", json=body)


@pytest.mark.parametrize(
    "model, mode",
    [("mayura:v1", "modern-colloquial"), ("sarvam-translate:v1", "formal")],
)
def test_the_request_each_model_is_sent(client, sarvam, monkeypatch, model, mode):
    monkeypatch.setattr(settings, "SARVAM_TRANSLATE_MODEL", model)
    response = ask(client)
    assert response.status_code == 200
    assert response.json() == {"translated_text": TRANSLATED}
    [request] = sarvam.requests
    assert str(request.url) == "https://api.sarvam.ai/translate"
    assert request.method == "POST"
    assert request.headers["api-subscription-key"] == KEY
    assert "authorization" not in request.headers
    assert json.loads(request.content) == {
        "input": SECRET_TEXT,
        "source_language_code": "en-IN",
        "target_language_code": "hi-IN",
        "model": model,
        "mode": mode,
    }


def test_the_same_language_is_returned_unchanged_without_a_request(client, sarvam):
    response = ask(client, source="ta-IN", target="ta-IN")
    assert response.json() == {"translated_text": SECRET_TEXT}
    assert sarvam.requests == []


def test_without_a_key_nothing_is_sent(client, sarvam, monkeypatch):
    monkeypatch.setattr(settings, "SARVAM_API_KEY", None)
    response = ask(client)
    assert (response.status_code, response.json()["detail"]) == (503, sarvam_translate.NOT_SET_UP)
    assert sarvam.requests == []


def refused(status):
    return httpx.Response(status, json={"error": {"message": SECRET_TEXT, "code": "x"}})


@pytest.mark.parametrize(
    "reply, message",
    [
        (httpx.ReadTimeout("slow"), sarvam_translate.BUSY),
        (httpx.ConnectError("down"), sarvam_translate.BUSY),
        (refused(429), sarvam_translate.BUSY),
        (refused(500), sarvam_translate.BUSY),
        (refused(503), sarvam_translate.BUSY),
        (httpx.Response(200, text="not json"), sarvam_translate.BUSY),
        (httpx.Response(200, json={}), sarvam_translate.BUSY),
        (httpx.Response(200, json=["a list"]), sarvam_translate.BUSY),
        (httpx.Response(200, json={"translated_text": "  "}), sarvam_translate.BUSY),
        (httpx.Response(200, json={"translated_text": None}), sarvam_translate.BUSY),
        (refused(400), sarvam_translate.UNAVAILABLE),
        (refused(402), sarvam_translate.UNAVAILABLE),
        (refused(403), sarvam_translate.UNAVAILABLE),
        (refused(422), sarvam_translate.UNAVAILABLE),
        (refused(404), sarvam_translate.UNAVAILABLE),
    ],
)
def test_a_failure_is_explained_and_not_retried(client, sarvam, logs, reply, message):
    sarvam.reply = reply
    response = ask(client)
    # Never 401 or 403: the dashboard signs out on a 401.
    assert (response.status_code, response.json()["detail"]) == (503, message)
    assert len(sarvam.requests) == 1
    written = "".join(logs)
    assert "[Translate]" in written
    assert SECRET_TEXT not in written and KEY not in written


def test_a_success_logs_neither_the_text_nor_the_key(client, sarvam, logs):
    assert ask(client).status_code == 200
    written = "".join(logs)
    assert SECRET_TEXT not in written and TRANSLATED not in written and KEY not in written


@pytest.mark.parametrize(
    "body",
    [
        {"text": "", "source_language": "en-IN", "target_language": "hi-IN"},
        {"text": "   ", "source_language": "en-IN", "target_language": "hi-IN"},
        {"text": "x" * 1001, "source_language": "en-IN", "target_language": "hi-IN"},
        {"text": "a\x00b", "source_language": "en-IN", "target_language": "hi-IN"},
        {"text": "hello", "source_language": "auto", "target_language": "hi-IN"},
        {"text": "hello", "source_language": "en-IN", "target_language": "fr-FR"},
        {"text": "hello", "source_language": "en-IN"},
    ],
)
def test_bad_requests_are_refused_before_anything_is_sent(client, sarvam, body):
    assert client.post("/api/translate", json=body).status_code == 422
    assert sarvam.requests == []


def test_a_sign_in_is_needed(client, sarvam):
    client.headers.pop("Authorization")
    assert ask(client).status_code == 401
    assert sarvam.requests == []


def used():
    rows = database.table("translation_usage").select("*").execute().data
    return {(r["user_id"], r["day"]): r["characters"] for r in rows}


def test_an_account_has_a_daily_allowance(client, backend, sarvam, monkeypatch):
    monkeypatch.setattr(settings, "MAX_DAILY_TRANSLATED_CHARS_PER_USER", 10)
    now = datetime(2026, 3, 4, 23, 59, tzinfo=UTC)
    monkeypatch.setattr(database, "utc_now", lambda: now)

    assert ask(client, text="x" * 11).status_code == 429  # more than a whole day's allowance
    assert ask(client, text="x" * 6).status_code == 200
    over = ask(client, text="x" * 5)
    assert over.status_code == 429 and "midnight UTC" in over.json()["detail"]
    assert ask(client, text="x" * 4).status_code == 200  # exactly the allowance
    assert ask(client, text="x").status_code == 429
    assert len(sarvam.requests) == 2  # nothing over the limit was sent
    assert used() == {(USER_ID, "2026-03-04"): 10}

    now = datetime(2026, 3, 5, 0, 1, tzinfo=UTC)
    assert ask(client, text="x" * 6).status_code == 200


@pytest.mark.asyncio
async def test_one_accounts_use_does_not_count_against_another(backend):
    assert await database.take_translation_allowance(USER_ID, 8, 10)
    assert await database.take_translation_allowance(OTHER_USER_ID, 8, 10)
    assert not await database.take_translation_allowance(USER_ID, 8, 10)


def test_deleting_the_account_removes_its_count(client, sarvam):
    assert ask(client).status_code == 200
    assert used()
    assert client.delete("/api/user/account").status_code == 204
    assert used() == {}
