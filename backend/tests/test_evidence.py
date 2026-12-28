"""In the parent's own words: the line of theirs behind each worry in a note."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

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


def choice(question: dict, pick: tuple[str, float] | dict[str, float]) -> dict:
    """Either an option with its share, the rest spread evenly, or every option's share."""
    if isinstance(pick, tuple):
        option, probability = pick
        others = [key for key in question["criteria"] if key != option]
        pick = {key: (1 - probability) / len(others) for key in others} | {option: probability}
    best = max(pick, key=pick.__getitem__)
    return {"type": "choice", "choice": best, "confidence": pick[best], "probabilities": pick}


@pytest.fixture
def prism(monkeypatch):
    """The Decisions API, as documented: it says knee pain was line 1 and finds no chest pain."""
    server = type("Server", (), {})()
    server.requests, server.status, server.delay, server.raw = [], 200, 0.0, None
    server.answers = {KNEE: ("line_1", 0.93), CHEST: ("none", 0.97)}
    server.family = ("none", 0.99)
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
            key: choice(q, server.family if key == "family" else
                        next(v for worry, v in server.answers.items() if f'"{worry}"' in q["instructions"]))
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
        # Each line comes with what it answered, so that a bare "yes" can be understood.
        assert question["criteria"]["line_1"] == (
            'Asked "Kaisi hain? Seene mein dard to nahi?", the parent said: "ghutne mein kal se dard hai"'
        )
        assert question["criteria"]["line_3"] == 'Asked "Aur neend?", the parent said: "theek se soyi"'
    assert list(body["questions"]) == ["worry_0", "worry_1", "family"]
    assert "agreeing to what they were asked" in body["questions"]["worry_0"]["instructions"]
    assert "family line" not in json.dumps(note) and "family_line" not in note


@pytest.mark.parametrize(
    ("shares", "line"),
    [
        ({"line_1": 0.9, "line_3": 0.05, "none": 0.05}, 1),
        # Said twice: no line has 0.7, but the model is 96% sure that they said it.
        ({"line_1": 0.5, "line_3": 0.46, "none": 0.04}, 1),
        ({"line_1": 0.3, "line_3": 0.55, "none": 0.15}, 3),
        ({"line_1": 0.4, "line_3": 0.31, "none": 0.29}, 1),
        ({"line_1": 0.4, "line_3": 0.29, "none": 0.31}, None),
        ({"line_1": 0.45, "line_3": 0.05, "none": 0.5}, None),
        # An answer that leaves options out claims no more than it names.
        ({"line_1": 0.3}, None),
    ],
    ids=["one-line", "said-twice", "the-likelier-line", "just-sure", "just-unsure", "half-none", "partial"],
)
async def test_a_line_is_shown_only_when_they_surely_said_it(
    backend, llm, prism, add_parent, add_log, shares, line
):
    prism.answers[KNEE] = shares
    note = (await finish(add_parent, add_log))["extracted_data"]
    assert note["evidence"][0] == {"concern": KNEE, "line": line}


@pytest.mark.parametrize(
    ("transcript", "offered"),
    [
        ("Assistant: Pain in your chest?\nUser: yes", 'Asked "Pain in your chest?", the parent said: "yes"'),
        ("Assistant: Pain in your chest?\nUser: no", 'Asked "Pain in your chest?", the parent said: "no"'),
        # The companion's last words before it, past a line of the parent's own.
        ("Assistant: Pain?\nUser: yes\nUser: since last night", 'Asked "Pain?", the parent said: "since last night"'),
        ("User: my chest hurts", 'The parent said: "my chest hurts"'),
    ],
    ids=["yes", "no", "second-line", "unprompted"],
)
def test_each_line_is_offered_with_what_it_answered(transcript, offered):
    lines = transcript.split("\n")
    options = evidence.parent_lines(transcript)
    question = evidence._question("chest pain", lines, options)
    assert list(question["criteria"].values())[-2] == offered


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


@pytest.mark.parametrize("off", ["the flag", "no key"])
async def test_nothing_is_asked_when_there_is_nothing_to_ask(
    backend, llm, prism, add_parent, add_log, monkeypatch, off
):
    if off == "the flag":
        monkeypatch.setattr(settings, "NOTE_EVIDENCE", False)
    else:
        monkeypatch.setattr(settings, "SARVAM_API_KEY", None)
    note = (await finish(add_parent, add_log))["extracted_data"]
    assert prism.requests == [] and "evidence_pending" not in note and "evidence" not in note


@pytest.mark.parametrize(
    ("family", "kept"),
    [(("line_3", 0.9), {"line": 3}), (("line_3", 0.3), None), (("none", 0.99), None)],
    ids=["sure", "unsure", "none"],
)
async def test_a_call_with_no_worry_is_still_asked_what_is_for_the_family(
    backend, llm, prism, add_parent, add_log, client, family, kept
):
    llm.update(concerns=[], mobility_issues=[])
    prism.family = family
    log = await finish(add_parent, add_log)
    [request] = prism.requests
    question = request["body"]["questions"]["family"]
    assert list(request["body"]["questions"]) == ["family"]
    assert list(question["criteria"]) == ["line_1", "line_3", "none"]
    note = log["extracted_data"]
    assert note.get("family_line") == kept and "evidence" not in note and "evidence_pending" not in note
    [listed] = client.get(f"/api/parents/{log['parent_id']}/logs").json()
    assert listed["family_line"] == kept


@pytest.mark.parametrize(
    ("minutes", "made", "waiting"),
    [(1, "marked", True), (11, "marked", False), (1, True, True), (11, True, False)],
    ids=["a-check-running", "cut-short", "old-mark-new-call", "old-mark-old-call"],
)
async def test_a_check_that_was_cut_short_is_not_waited_for(
    backend, add_parent, add_log, client, minutes, made, waiting
):
    """#86. A mark saved before it kept its time goes by the time of the call."""
    parent = add_parent()
    then = datetime.now(UTC) - timedelta(minutes=minutes)
    mark = then.isoformat() if made == "marked" else True
    created = then if made is True else datetime.now(UTC) - timedelta(minutes=30)
    add_log(parent, created_at=created.isoformat(), extracted_data={"evidence_pending": mark})
    [listed] = client.get(f"/api/parents/{parent['id']}/logs").json()
    assert (listed["evidence_pending"], listed["evidence"]) == (waiting, [])


async def test_the_api_says_where_they_said_it(backend, llm, prism, add_parent, add_log, client):
    log = await finish(add_parent, add_log)
    [listed] = client.get(f"/api/parents/{log['parent_id']}/logs").json()
    assert listed["evidence"] == [{"concern": KNEE, "line": 1}, {"concern": CHEST, "line": None}]
    assert listed["evidence_pending"] is False


async def test_a_yes_to_a_dose_question_is_not_evidence_of_a_family_fact(monkeypatch):
    from app.services.call_notes import UNVERIFIED

    async def picks(*args):
        answer = evidence.Answer(1, 1, 1)
        return {KNEE: answer}, answer, []

    monkeypatch.setattr(evidence, "ask_about", picks)
    note = {"summary": UNVERIFIED, "concerns": [KNEE]}
    found, _ = await evidence.find("Assistant: Did you take your tablet?\nUser: Yes", note)
    assert found == {"evidence": [{"concern": KNEE, "line": None}]}
