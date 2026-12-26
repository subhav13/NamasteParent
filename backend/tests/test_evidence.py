"""In the parent's own words: the line of theirs behind each worry in a note."""

import asyncio
import json

import httpx
import pytest

from app import database
from app.services import evidence, memory_service, post_call, summarize
from app.services.summarize import ExtractedReport
from config import settings

TRANSCRIPT = "\n".join(
    [
        "Assistant: Kaisi hain? Seene mein dard to nahi?",
        "User: ghutne mein kal se dard hai",
        "Assistant: Aur neend?",
        "User: theek se soyi",
    ]
)
KNEE, CHEST = "knee pain since yesterday", "chest pain"


def choice(question: dict, option: str, probability: float) -> dict:
    others = [key for key in question["criteria"] if key != option]
    shares = {key: (1 - probability) / len(others) for key in others}
    return {"type": "choice", "choice": option, "confidence": probability,
            "probabilities": shares | {option: probability}}  # fmt: skip


@pytest.fixture
def prism(monkeypatch):
    """The Decisions API, as documented: it says knee pain was line 1 and finds no chest pain."""
    server = type("Server", (), {})()
    server.requests, server.status, server.delay, server.raw = [], 200, 0.0, None
    server.answers = {KNEE: ("line_1", 0.93), CHEST: ("none", 0.97)}
    real = httpx.AsyncClient

    async def handler(request):
        body = json.loads(request.content)
        server.requests.append({"headers": request.headers, "url": str(request.url), "body": body})
        await asyncio.sleep(server.delay)
        if server.status != 200:
            return httpx.Response(server.status, json={"error": {"message": "no"}})
        if server.raw is not None:
            return httpx.Response(200, content=server.raw)
        answers = {
            key: choice(q, *next(v for worry, v in server.answers.items() if f'"{worry}"' in q["instructions"]))
            for key, q in body["questions"].items()
        }  # fmt: skip
        return httpx.Response(200, json={"model": body["model"], "answers": answers})

    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    return server


@pytest.fixture
def llm(monkeypatch):
    note = {"concerns": [KNEE, CHEST], "mobility_issues": [KNEE]}

    async def extract(system, prompt, schema):
        return ExtractedReport(medicines=[], summary="Asha has knee pain since yesterday.", **note)

    async def condense(system, prompt, schema):
        return schema(context="note")

    monkeypatch.setattr(summarize, "generate_json", extract)
    monkeypatch.setattr(memory_service, "generate_json", condense)
    return note


async def finish(add_parent, add_log) -> dict:
    parent = add_parent()
    log = add_log(parent, status="in-progress")
    await post_call.finalize_call(
        log["id"], dict(parent), TRANSCRIPT,
        accepted_metrics={}, dynamic_reschedule=None, voicemail=False,
    )  # fmt: skip
    return await database.get_call_log(log["id"])


def test_only_the_parents_lines_can_be_chosen():
    assert evidence.parent_lines(TRANSCRIPT) == {"line_1": 1, "line_3": 3}
    assert evidence.parent_lines("Assistant: User: hello\nUser:   \n") == {}


async def test_a_note_gets_the_line_that_says_each_worry(backend, llm, prism, add_parent, add_log):
    log = await finish(add_parent, add_log)
    note = log["extracted_data"]
    assert note["evidence"] == [{"concern": KNEE, "line": 1}, {"concern": CHEST, "line": None}]
    assert "evidence_pending" not in note and note["concerns"] == [KNEE, CHEST]

    [request] = prism.requests
    assert request["url"] == "https://api.sarvam.ai/v2/systemone"
    assert request["headers"]["api-subscription-key"] == "test-key"
    body = request["body"]
    assert (body["model"], body["state"]) == ("sarvam-prism", TRANSCRIPT)
    for question in body["questions"].values():
        assert question["type"] == "choice"
        # The companion's words are never offered as the parent's.
        assert list(question["criteria"]) == ["line_1", "line_3", "none"]
        assert question["criteria"]["line_1"] == "ghutne mein kal se dard hai"


@pytest.mark.parametrize(("probability", "line"), [(0.71, 1), (0.69, None), (0.4, None)])
async def test_an_unsure_answer_is_not_shown_as_their_words(
    backend, llm, prism, add_parent, add_log, probability, line
):
    prism.answers[KNEE] = ("line_1", probability)
    note = (await finish(add_parent, add_log))["extracted_data"]
    assert note["evidence"][0] == {"concern": KNEE, "line": line}


@pytest.mark.parametrize(
    "problem",
    [
        {"status": 402}, {"status": 429}, {"status": 500},
        {"raw": b"not json"}, {"raw": b"{}"}, {"raw": b'{"answers": {}}'},
        {"raw": b'{"answers": {"worry_0": {"type": "noul", "noul": 0.9},'
                b' "worry_1": {"type": "noul", "noul": 0.9}}}'},
        # A line that was not offered, such as the companion's, is no answer at all.
        {"answers": {KNEE: ("line_0", 0.99), CHEST: ("none", 0.99)}},
        {"delay": 0.2},
    ],
)  # fmt: skip
async def test_without_an_answer_the_note_is_as_it_was(
    backend, llm, prism, add_parent, add_log, monkeypatch, problem
):
    monkeypatch.setattr(evidence, "TIMEOUT_SECONDS", 0.05)
    if "answers" in problem:
        # The stand-in shares out the rest of the probability, so it names an option not offered.
        prism.answers = problem["answers"]
    else:
        vars(prism).update(problem)
    log = await finish(add_parent, add_log)
    note = log["extracted_data"]
    assert (log["status"], note["concerns"]) == ("completed", [KNEE, CHEST])
    assert "evidence" not in note and "evidence_pending" not in note


@pytest.mark.parametrize("off", ["the flag", "no key", "no worry"])
async def test_nothing_is_asked_when_there_is_nothing_to_ask(
    backend, llm, prism, add_parent, add_log, monkeypatch, off
):
    if off == "the flag":
        monkeypatch.setattr(settings, "NOTE_EVIDENCE", False)
    elif off == "no key":
        monkeypatch.setattr(settings, "SARVAM_API_KEY", None)
    else:
        llm.update(concerns=[], mobility_issues=[])
    note = (await finish(add_parent, add_log))["extracted_data"]
    assert prism.requests == [] and "evidence_pending" not in note and "evidence" not in note


async def test_the_api_says_where_they_said_it(backend, llm, prism, add_parent, add_log, client):
    log = await finish(add_parent, add_log)
    [listed] = client.get(f"/api/parents/{log['parent_id']}/logs").json()
    assert listed["evidence"] == [{"concern": KNEE, "line": 1}, {"concern": CHEST, "line": None}]
    assert listed["evidence_pending"] is False
