"""Check-in notes in the family's reading language: after a call, on request and in the lists."""

import json

import httpx
import pytest
from conftest import OTHER_USER_ID, USER_ID

from app import database
from app.security import tokens
from app.services import memory_service, post_call, sarvam_translate, summarize
from app.services.summarize import ExtractedReport
from config import settings

TRANSCRIPT = "Assistant: Namaste\nUser: haan maine nashta kar liya hai"
SUMMARY, WORRY = "Asha had a good breakfast.", "Knee pain since morning"


@pytest.fixture
def sarvam(monkeypatch):
    """Translates by naming the target language, so a test can see what went where."""
    server = type("Server", (), {})()
    server.requests, server.status = [], 200
    real = httpx.AsyncClient

    def handler(request):
        if not request.url.path.endswith("/translate"):
            return httpx.Response(503, json={})  # the note's other request has its own tests
        body = json.loads(request.content)
        server.requests.append(body)
        if server.status != 200:
            return httpx.Response(server.status, json={})
        text = f"{body['target_language_code']}: {body['input']}"
        return httpx.Response(200, json={"translated_text": text})

    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs),
    )
    return server


@pytest.fixture
def llm(monkeypatch):
    async def extract(system, prompt, schema):
        return ExtractedReport(medicines=[], summary=SUMMARY, concerns=[WORRY])

    async def condense(system, prompt, schema):
        return schema(context="note")

    monkeypatch.setattr(summarize, "generate_json", extract)
    monkeypatch.setattr(memory_service, "generate_json", condense)


def reads_in(backend, language):
    backend.db.real.run(
        database.table("users")
        .update({"reading_language": language})
        .eq("id", USER_ID)
        .statement()
    )


def stored():
    return database.table("call_translations").select("*").execute().data


async def finish_call(add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await post_call.finalize_call(
        log["id"],
        dict(parent),
        TRANSCRIPT,
        accepted_metrics={},
        dynamic_reschedule=None,
        voicemail=False,
    )
    return parent, log


def completed(add_parent, add_log, **values):
    parent = add_parent()
    values = {"summary": SUMMARY, "extracted_data": {"concerns": [WORRY]}, **values}
    return parent, add_log(parent, status="completed", **values)


def ask(client, parent, log, language="bn-IN"):
    url = f"/api/parents/{parent['id']}/logs/{log['id']}/translation"
    return client.post(url, json={"language": language})


@pytest.mark.asyncio
async def test_a_finished_call_is_translated_for_the_family(backend, llm, sarvam, add_parent, add_log):
    reads_in(backend, "ta-IN")
    _, log = await finish_call(add_parent, add_log)
    assert [(r["call_log_id"], r["language"]) for r in stored()] == [(log["id"], "ta-IN")]
    assert stored()[0]["summary"] == f"ta-IN: {SUMMARY}"
    assert stored()[0]["concerns"] == [f"ta-IN: {WORRY}"]
    assert [(r["input"], r["source_language_code"]) for r in sarvam.requests] == [
        (SUMMARY, "en-IN"),
        (WORRY, "en-IN"),
    ]
    assert log["summary"] == SUMMARY  # the English stays on the call
    assert database.table("translation_usage").select("*").execute().data == []  # not counted


@pytest.mark.asyncio
@pytest.mark.parametrize("language", [None, "en-IN"])
async def test_an_english_reader_needs_no_translation(
    backend, llm, sarvam, add_parent, add_log, language
):
    reads_in(backend, language)
    await finish_call(add_parent, add_log)
    assert sarvam.requests == [] and stored() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["sarvam refuses", "no key", "the table is unwritable"])
async def test_a_failed_translation_leaves_the_call_as_it_was(
    backend, llm, sarvam, add_parent, add_log, monkeypatch, problem
):
    reads_in(backend, "ta-IN")
    if problem == "sarvam refuses":
        sarvam.status = 500
    elif problem == "no key":
        monkeypatch.setattr(settings, "SARVAM_API_KEY", None)
    else:
        backend.db.fail("call_translations", "upsert", database.DatabaseError("down"))
    parent, log = await finish_call(add_parent, add_log)
    assert (log["status"], log["summary"]) == ("completed", SUMMARY)
    assert parent["call_count"] == 1 and parent["next_call_at"]
    assert stored() == []


def test_a_note_is_translated_once_and_then_read(client, sarvam, add_parent, add_log):
    parent, log = completed(add_parent, add_log)
    first = ask(client, parent, log)
    assert first.status_code == 200
    assert first.json() == {
        "language": "bn-IN",
        "summary": f"bn-IN: {SUMMARY}",
        "concerns": [f"bn-IN: {WORRY}"],
    }
    assert len(sarvam.requests) == 2
    assert ask(client, parent, log).json() == first.json()
    assert len(sarvam.requests) == 2  # the second read sends nothing
    used = database.table("translation_usage").select("*").execute().data
    assert [r["characters"] for r in used] == [len(SUMMARY) + len(WORRY)]


def test_english_is_the_note_itself(client, sarvam, add_parent, add_log):
    parent, log = completed(add_parent, add_log)
    response = ask(client, parent, log, "en-IN")
    assert response.json() == {"language": "en-IN", "summary": SUMMARY, "concerns": [WORRY]}
    assert sarvam.requests == [] and stored() == []


def test_a_saved_note_stays_free_past_the_allowance(
    client, sarvam, add_parent, add_log, monkeypatch
):
    parent, log = completed(add_parent, add_log)
    assert ask(client, parent, log).status_code == 200
    monkeypatch.setattr(settings, "MAX_DAILY_TRANSLATED_CHARS_PER_USER", 0)
    assert ask(client, parent, log).status_code == 200
    assert ask(client, parent, log, "ta-IN").status_code == 429


def test_a_failure_is_explained_and_nothing_is_saved(client, sarvam, add_parent, add_log):
    parent, log = completed(add_parent, add_log)
    sarvam.status = 429
    response = ask(client, parent, log)
    assert (response.status_code, response.json()["detail"]) == (503, sarvam_translate.BUSY)
    assert stored() == []


def test_a_long_note_is_cut_to_what_the_model_takes(client, sarvam, add_parent, add_log):
    parent, log = completed(add_parent, add_log, summary="x" * 1500, extracted_data={})
    assert ask(client, parent, log).status_code == 200
    assert [len(r["input"]) for r in sarvam.requests] == [1000]


@pytest.mark.parametrize("summary", [None, "  "])
def test_a_call_without_a_summary_has_nothing_to_translate(
    client, sarvam, add_parent, add_log, summary
):
    parent, log = completed(add_parent, add_log, summary=summary)
    assert ask(client, parent, log).status_code == 404
    assert sarvam.requests == []


def test_only_the_owner_can_translate_a_call(client, backend, sarvam, add_parent, add_log):
    parent, log = completed(add_parent, add_log)
    other_parent, other_log = completed(add_parent, add_log)
    # Another person's call, asked for through a parent of one's own.
    assert ask(client, parent, other_log).status_code == 404
    backend.db.add(
        "user_credentials", {"user_id": OTHER_USER_ID, "password_hash": "unused", "token_version": 0}
    )
    client.headers["Authorization"] = f"Bearer {tokens.issue(OTHER_USER_ID, 0)}"
    assert ask(client, parent, log).status_code == 403
    client.headers.pop("Authorization")
    assert ask(client, parent, log).status_code == 401
    assert sarvam.requests == []


def test_the_lists_carry_the_note_in_the_readers_language(
    client, backend, sarvam, add_parent, add_log
):
    parent, log = completed(add_parent, add_log)
    assert ask(client, parent, log, "bn-IN").status_code == 200

    def translations():
        history = client.get(f"/api/parents/{parent['id']}/logs").json()
        latest = client.get("/api/parents").json()[0]["call_logs"]
        return history[0]["translation"], latest[0]["translation"]

    assert translations() == (None, None)  # this reader reads English
    reads_in(backend, "ta-IN")
    assert translations() == (None, None)  # and nothing is saved in Tamil
    reads_in(backend, "bn-IN")
    expected = {"language": "bn-IN", "summary": f"bn-IN: {SUMMARY}", "concerns": [f"bn-IN: {WORRY}"]}
    assert translations() == (expected, expected)


def test_deleting_the_account_removes_the_translations(client, sarvam, add_parent, add_log):
    parent, log = completed(add_parent, add_log)
    assert ask(client, parent, log).status_code == 200
    assert stored()
    assert client.delete("/api/user/account").status_code == 204
    assert stored() == []
