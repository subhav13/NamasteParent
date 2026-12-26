"""Dictate: one request built to Sarvam's published API, and what comes of each kind of answer.

`fixtures/dictate.json` holds the field names and lists of the published specification, so that a
wrong field name fails here and not on the maintainer's credits.
"""

import copy
import json
import re
from email import message_from_bytes
from email.policy import HTTP
from pathlib import Path

import httpx
import pytest

from app import languages
from app.services import dictation
from config import settings

SPEC = json.loads((Path(__file__).parent / "fixtures" / "dictate.json").read_text())
AUDIO = b"\x1aE\xdf\xa3" + bytes(400)
NAMES = ["Sunita", "Ananya", "Metformin", "Sunita", "", "x" * 80]


@pytest.fixture
def sarvam(monkeypatch):
    server = type("Server", (), {})()
    server.requests, server.status, server.body = [], 200, copy.deepcopy(SPEC["response"])
    real = httpx.AsyncClient

    def handler(request):
        server.requests.append(request)
        if isinstance(server.body, Exception):
            raise server.body
        return httpx.Response(server.status, json=server.body, headers={"location": "http://elsewhere/"})

    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    return server


def parts(request) -> dict:
    """The multipart form as sent: each field's value, and the file's name, type and bytes."""
    head = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
    found = {}
    for part in message_from_bytes(head + request.content, policy=HTTP).iter_parts():
        name = part.get_param("name", header="content-disposition")
        assert name not in found, name  # a repeated field is refused
        if name == "file":
            found[name] = (part.get_filename(), part.get_content_type(), part.get_payload(decode=True))
        else:
            found[name] = part.get_payload(decode=True).decode()
    return found


async def test_one_request_as_the_published_api_describes_it(sarvam):
    heard = await dictation.dictate(AUDIO, "audio/webm", "hi-IN", NAMES)
    [request] = sarvam.requests
    assert str(request.url) == SPEC["url"] == settings.SARVAM_DICTATE_URL
    assert request.method == "POST" and request.headers[SPEC["key_header"]] == "test-key"
    form = parts(request)
    assert set(form) <= set(SPEC["request_fields"]) and all(value for value in form.values())
    assert form["file"] == ("note.webm", "audio/webm", AUDIO)
    assert form["language_code"] == "hi-IN" and form["mode"] in SPEC["mode"]
    assert form["model"] == "dictate-v1"
    # The names, once each, cut to the longest a word may be, and nothing else about them.
    vocabulary = json.loads(form["vocabulary"])
    assert [entry["word"] for entry in vocabulary] == ["Sunita", "Ananya", "Metformin", "x" * 64]
    assert all(set(entry) <= set(SPEC["vocabulary_entry_fields"]) for entry in vocabulary)
    rules = form["output_rules"]
    assert len(rules) <= SPEC["max_output_rules_characters"] and '"questions"' in rules
    assert "at most two" in rules and "Hindi" in rules
    assert heard.transcript == SPEC["response"]["transcript"]
    assert heard.text == SPEC["response"]["text"]
    assert heard.changed == [("Sunitha", "Sunita")]
    assert heard.questions == ["क्या physio आया था?", "कल रात आप सोईं?"]


@pytest.mark.parametrize("code", list(languages.READING_LANGUAGES))
async def test_each_language_goes_as_dictate_spells_it(sarvam, code):
    await dictation.dictate(AUDIO, "audio/mp4", code, ["Sunita"])
    sent = parts(sarvam.requests[0])["language_code"]
    assert sent in SPEC["language_code"]
    assert sent == ("or-IN" if code == "od-IN" else code)
    assert parts(sarvam.requests[0])["file"][0] == "note.mp4"


def test_it_stops_well_inside_what_sarvam_takes():
    assert dictation.MAX_SECONDS < SPEC["max_clip_seconds"]
    assert dictation.MAX_BYTES <= SPEC["max_file_bytes"]
    assert set(SPEC["response_required"]) <= set(SPEC["response"])


async def test_a_note_with_no_name_to_spell_sends_no_vocabulary(sarvam):
    await dictation.dictate(AUDIO, "audio/webm", "en-IN", [])
    assert "vocabulary" not in parts(sarvam.requests[0])


def _degraded(body):
    body["degraded"], body["text"] = "llm_timeout", body["transcript"]


def _output(text, degraded=None):
    return lambda body: body["output"].update(text=text, degraded=degraded)


@pytest.mark.parametrize(
    "change",
    [
        _degraded,
        _output(None, "llm_error"),
        _output('{"questions": ["a?"]}', "llm_length"),
        _output("Here are the questions: ask her"),
        _output('["a?"]'),
        _output('{"questions": "a?"}'),
        _output('{"questions": []}'),
        _output('{"questions": ["a?", "b?", "c?"]}'),
        _output('{"questions": ["a?", 2]}'),
        _output('{"questions": [" "]}'),
        lambda body: body.pop("output"),
    ],
)
async def test_without_the_json_that_was_asked_for_the_family_gets_the_plain_text(sarvam, change):
    change(sarvam.body)
    heard = await dictation.dictate(AUDIO, "audio/webm", "hi-IN", [])
    assert heard.questions == [] and heard.text == sarvam.body["text"]


async def test_json_in_a_code_fence_is_still_read(sarvam):
    sarvam.body["output"]["text"] = '```json\n{"questions": ["  क्या  physio आया? "]}\n```'
    assert (await dictation.dictate(AUDIO, "audio/webm", "hi-IN", [])).questions == ["क्या physio आया?"]


@pytest.mark.parametrize(
    "status, body",
    [
        (400, {"error": {"code": "invalid_request_error", "message": "too long"}}),
        (307, {}),  # followed, it would send the key without encryption
        (429, {}),
        (500, {}),
        (503, {}),
        (200, {"text": "x"}),
        (200, httpx.ConnectError("down")),
    ],
)
async def test_a_failure_is_one_request_and_a_safe_message(sarvam, status, body, caplog):
    sarvam.status, sarvam.body = status, body
    with pytest.raises(dictation.DictationFailed, match=re.escape(dictation.BUSY)):
        await dictation.dictate(AUDIO, "audio/webm", "hi-IN", ["Sunita"])
    assert len(sarvam.requests) == 1
    assert "Sunita" not in caplog.text and "too long" not in caplog.text
