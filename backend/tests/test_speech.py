"""The first thing to say, heard and written in Latin letters: the two routes and their limit."""

import base64
import io
import json
import wave

import httpx
import pytest
from conftest import USER_ID

from app import database
from app.services import speech
from config import settings

SENTENCE = "आज आपने क्या खाया?"
SOUND = b"\x01\x00\x02\x00" * 800


class Bulbul:
    """Stands where Bulbul's socket does: what it was sent, and what it answers."""

    def __init__(self):
        self.sent, self.opened = [], []
        self.replies = [
            {"type": "audio", "data": {"audio": base64.b64encode(SOUND).decode()}},
            {"type": "event", "data": {"event_type": "final"}},
        ]

    def __call__(self, url, additional_headers):
        self.opened.append((url, additional_headers))
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def __aiter__(self):
        for reply in self.replies:
            yield json.dumps(reply)


@pytest.fixture
def bulbul(monkeypatch):
    server = Bulbul()
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(speech, "connect", server)
    return server


@pytest.fixture
def letters(monkeypatch):
    """Stands where Sarvam's Transliterate does."""
    server = type("Server", (), {})()
    server.requests, server.status, server.body = [], 200, {"transliterated_text": "aaj aapne kya khaya?"}
    real = httpx.AsyncClient

    def handler(request):
        server.requests.append(request)
        return httpx.Response(server.status, json=server.body)

    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    return server


def used() -> int:
    rows = database.table("translation_usage").select("*").execute().data
    return sum(row["characters"] for row in rows if row["user_id"] == USER_ID)


def say(client, text=SENTENCE, language="hi-IN"):
    return client.post("/api/speech", json={"text": text, "language": language})


def test_a_sentence_is_spoken_in_the_voice_that_calls_them(client, bulbul):
    response = say(client, language="od-IN")
    assert (response.status_code, response.headers["content-type"]) == (200, "audio/wav")
    assert response.headers["cache-control"] == "private, no-store"
    with wave.open(io.BytesIO(response.content)) as file:
        assert (file.getframerate(), file.getnchannels(), file.readframes(file.getnframes())) == (16000, 1, SOUND)
    [(url, headers)] = bulbul.opened
    assert url.startswith("wss://api.sarvam.ai/text-to-speech/ws?model=bulbul")
    assert headers == {"api-subscription-key": "test-key"}
    config, text, flush = bulbul.sent
    assert config["data"]["speaker"] == speech.voice_for("od-IN")
    assert (config["data"]["language_code"], text["data"]["text"], flush["type"]) == ("od-IN", SENTENCE, "flush")


@pytest.mark.parametrize(
    "replies",
    [
        [{"type": "error", "data": {"code": 429, "message": "no"}}],
        [{"type": "event", "data": {"event_type": "final"}}],
        # Cut off before the end: half a sentence could say something else.
        [{"type": "audio", "data": {"audio": base64.b64encode(SOUND).decode()}}],
        [{"type": "audio", "data": {}}],
    ],
    ids=["refused", "silent", "cut-off", "unreadable"],
)
def test_no_part_of_a_failed_sentence_is_played(client, bulbul, replies):
    bulbul.replies = replies
    response = say(client)
    assert (response.status_code, response.json()["detail"]) == (503, speech.BUSY)


@pytest.mark.parametrize(
    ("text", "language"), [("x" * 301, "hi-IN"), ("   ", "hi-IN"), (SENTENCE, "en-IN"), (SENTENCE, "fr-FR")]
)
def test_only_a_short_sentence_in_a_call_language_is_spoken(client, bulbul, letters, text, language):
    assert say(client, text, language).status_code == 422
    assert bulbul.opened == [] and used() == 0


@pytest.mark.parametrize("route", ["speech", "transliterate"])
def test_both_count_against_the_days_allowance(client, bulbul, letters, monkeypatch, route):
    monkeypatch.setattr(settings, "MAX_DAILY_TRANSLATED_CHARS_PER_USER", len(SENTENCE) + 1)
    body = {"text": SENTENCE, "language": "hi-IN"}
    assert client.post(f"/api/{route}", json=body).status_code == 200
    assert used() == len(SENTENCE)
    sent = len(bulbul.opened) + len(letters.requests)
    assert client.post(f"/api/{route}", json=body).status_code == 429
    assert len(bulbul.opened) + len(letters.requests) == sent


@pytest.mark.parametrize("route", ["speech", "transliterate"])
def test_without_a_key_nothing_is_sent_or_counted(client, bulbul, letters, monkeypatch, route):
    monkeypatch.setattr(settings, "SARVAM_API_KEY", None)
    response = client.post(f"/api/{route}", json={"text": SENTENCE, "language": "hi-IN"})
    assert response.status_code == 503 and "not set up" in response.json()["detail"]
    assert bulbul.opened == [] and letters.requests == [] and used() == 0


def test_latin_letters_are_asked_for_as_documented(client, letters):
    response = client.post("/api/transliterate", json={"text": SENTENCE, "language": "hi-IN"})
    assert response.json() == {"text": "aaj aapne kya khaya?"}
    [request] = letters.requests
    assert str(request.url) == "https://api.sarvam.ai/transliterate"
    assert request.headers["api-subscription-key"] == "test-key"
    assert json.loads(request.content) == {
        "input": SENTENCE, "source_language_code": "hi-IN", "target_language_code": "en-IN"
    }  # fmt: skip


@pytest.mark.parametrize(
    ("status", "body"), [(500, {}), (200, {}), (200, {"transliterated_text": "  "}), (200, [])]
)
def test_latin_letters_that_cannot_be_had_are_said_to_be_missing(client, letters, status, body):
    letters.status, letters.body = status, body
    response = client.post("/api/transliterate", json={"text": SENTENCE, "language": "hi-IN"})
    assert response.status_code == 503


@pytest.mark.parametrize("route", ["speech", "transliterate"])
def test_a_sign_in_is_needed(client, bulbul, letters, route):
    client.headers.pop("Authorization")
    response = client.post(f"/api/{route}", json={"text": SENTENCE, "language": "hi-IN"})
    assert response.status_code == 401
    assert bulbul.opened == [] and letters.requests == []
