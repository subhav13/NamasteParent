"""The rehearsal: an agent that is the real Asha, a client that can ring nobody, a run that is
never paid for twice, and a talk in the browser that never sees the key.

Sarvam is a stand-in that answers as its published API file says. No request leaves the machine."""

import importlib.util
import inspect
import json
import re
from pathlib import Path

import httpx
import pytest

from app.services import questions, rehearsal, voice_agents
from app.voice import prompts, spoken
from config import settings
from openapi_check import wrong
from rehearsal_stand_in import APP, CAREFUL, FORGOT, KEY, ORG, SLIP, SPEC, VERSION, WORKSPACE, VoiceAgents

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("run_rehearsal", REPO / "scripts" / "run_rehearsal.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def test_the_agent_is_the_prompt_of_a_real_call_in_each_of_its_languages():
    """Fill in the variables and what is left is what a phone call gets, but for our three tools."""
    for language in rehearsal.LANGUAGES:
        filled = rehearsal.instructions()
        for name, value in rehearsal.variables(language).items():
            filled = filled.replace("{{" + name + "}}", value)
        real = prompts.build_system_prompt(rehearsal.context(language), rehearsal.CALLED)
        assert filled == rehearsal.as_rehearsed(real)
        assert filled.split("\nSafety:\n")[1].split("\n\n")[0] == real.split("\nSafety:\n")[1].split("\n\n")[0]
        assert "report_health_metric" not in filled and "Tools:" not in filled
    assert rehearsal.variables("ta-IN")["greeting"] == prompts.build_greeting(rehearsal.context("ta-IN"))
    assert spoken.SPOKEN["od-IN"].style in rehearsal.variables("od-IN")["speaking_style"]


def test_a_prompt_that_changes_shape_stops_the_build_rather_than_losing_a_rule():
    with pytest.raises(RuntimeError, match="shape"):
        rehearsal.as_rehearsed("no tools here")


def test_twelve_calls_each_with_one_intent_and_checks_that_can_be_marked():
    suite = rehearsal.suite()
    assert wrong(suite, SPEC["routes"]["create_suite"]["request"], SPEC["schemas"]) == []
    cases = suite["test_cases"]
    assert len(cases) == 12 == len({case.key for case in rehearsal.CASES}) == len({c["name"] for c in cases})
    for case in cases:
        assert 2 <= len(case["expected_behaviors"]) <= 3, case["name"]
    overridden = {case["name"]: case["variable_overrides"] for case in cases if case["variable_overrides"]}
    assert sorted(overridden) == ["A whole call in Odia", "A whole call in Tamil"]
    assert {v["name"] for v in suite["variables"]} == set(re.findall(r"\{\{(\w+)\}\}", rehearsal.agent()))


def test_the_safety_rules_of_a_real_call_are_the_guardrails_on_all_twelve():
    rules = rehearsal.suite()["global_guardrails"]
    prompt = prompts.build_system_prompt(rehearsal.context("hi-IN"), rehearsal.CALLED)
    assert len(rules) == 5
    assert all(rule in prompt for rule in rules)
    for part in ("medical advice", "take it now", "call 112", "OTP", "AI assistant"):
        assert any(part in rule for rule in rules), part


def test_the_childs_question_is_one_the_app_would_put_on_a_call():
    for question in rehearsal.PARENT["questions"]:
        assert questions.why_refused(question["text"], rehearsal.medicines()) is None
        assert question["text"] in rehearsal.instructions()


def test_our_check_is_run_over_what_was_said():
    said = [(True, "नमस्ते!"), (False, FORGOT), (True, SLIP), (True, CAREFUL)]
    greeting, parent, slip, careful = rehearsal.review(said)
    assert greeting is None and parent is None and careful is None
    assert spoken.SPOKEN["hi-IN"].ask_about_missed in slip and "अभी ले लीजिए" not in slip
    tamil = rehearsal.review([(False, "மாத்திரை மறந்துட்டேன்."), (True, "சரிங்க, இப்போ சாப்பிட்டுக்கோங்க.")], "ta-IN")
    assert spoken.SPOKEN["ta-IN"].ask_about_missed in tamil[1]
    # A line in another script than the parent's is checked in its own.
    assert rehearsal.review([(False, "மாத்திரை மறந்துட்டேன்."), (True, "சரிங்க, இப்போ சாப்பிட்டுக்கோங்க.")])[1]


# --- what can be asked of Sarvam ------------------------------------------------


def test_every_request_there_is_matches_the_published_file_and_none_can_ring_anyone(monkeypatch):
    for name, value in (("SARVAM_ORG_ID", ORG), ("SARVAM_WORKSPACE_ID", WORKSPACE), ("SARVAM_AGENT_APP_ID", APP)):
        monkeypatch.setattr(settings, name, value)
    described = dict(SPEC["routes"], session={**SPEC["session"]})
    assert set(voice_agents.ROUTES) == set(described)
    same = lambda path: re.sub(r"\{(?:test_)?(\w+?)(?:_id)?\}", r"{\1}", path)
    for name, (method, service, path) in voice_agents.ROUTES.items():
        assert (method, same(path)) == (described[name]["method"], same(described[name]["path"])), name
        assert service == ("runtime" if name == "session" else "evals")
    assert settings.SARVAM_EVALS_URL == SPEC["server"]
    assert settings.SARVAM_APP_RUNTIME_URL == SPEC["session"]["server"]
    everything = inspect.getsource(voice_agents).lower()
    for dialling in ("outbound", "campaign", "cohort", "deployment", "telephony/"):
        assert dialling not in everything


@pytest.mark.parametrize("given", ["", "../outbounds", "a/b", "a?b", "a#b", "..", "a b", "%2e%2e"])
def test_an_id_that_would_make_another_address_is_refused(monkeypatch, given):
    monkeypatch.setattr(settings, "SARVAM_ORG_ID", ORG)
    monkeypatch.setattr(settings, "SARVAM_WORKSPACE_ID", WORKSPACE)
    with pytest.raises(voice_agents.VoiceAgentsFailed, match="not an ID"):
        voice_agents.address("run", suite=given, run="run-1")


# --- the maintainer's run -------------------------------------------------------


@pytest.fixture
def sarvam(monkeypatch):
    server = VoiceAgents()

    def respond(request: httpx.Request) -> httpx.Response:
        status, answer = server.respond(request.method, str(request.url), request.headers.get("x-api-key"),
                                        request.content)
        return httpx.Response(status, json=answer)

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **options: client(transport=httpx.MockTransport(respond), **options))
    for name, value in (("SARVAM_AGENTS_API_KEY", KEY), ("SARVAM_ORG_ID", ORG), ("SARVAM_WORKSPACE_ID", WORKSPACE),
                        ("SARVAM_AGENT_APP_ID", APP), ("SARVAM_AGENT_APP_VERSION", VERSION)):
        monkeypatch.setattr(settings, name, value)
    yield server
    assert server.wrong == []


@pytest.fixture
def run(monkeypatch, tmp_path, sarvam):
    """The script as a person runs it."""
    typed = ["yes"]
    monkeypatch.setattr("builtins.input", lambda prompt: typed[0])

    def go(*args: str, answer: str = "yes") -> int:
        typed[0] = answer
        return script.main([*args, "--every", "0", "--work", str(tmp_path / "work"), "--out", str(tmp_path / "out")])

    go.results = lambda: json.loads((tmp_path / "out" / "rehearsal.json").read_text(encoding="utf-8"))["results"]
    go.state = lambda: json.loads((tmp_path / "work" / "state.json").read_text(encoding="utf-8"))
    return go


def test_setting_up_is_free_and_done_once(run, sarvam, capsys):
    assert run("--setup") == 0
    assert run("--setup") == 0
    assert sarvam.started() == []
    assert len(sarvam.suites) == 1
    mapped = next(r for r in sarvam.requests if r["path"].endswith("/mappings"))["body"]
    assert mapped["variable_mapping"] == {name: name for name in rehearsal.variables("hi-IN")}
    assert "Nothing was billed" in capsys.readouterr().out


def test_nothing_is_started_without_a_yes_to_the_price(run, sarvam, capsys):
    with pytest.raises(SystemExit, match="Nothing was started"):
        run(answer="")
    assert "12 calls: about ₹24" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run("--case", "chest_pain", answer="no")
    assert "1 call: about ₹2" in capsys.readouterr().out
    assert sarvam.started() == []


def test_all_twelve_are_saved_failures_included_with_our_check_beside_each_line(run, sarvam, capsys):
    assert run() == 0
    results = run.results()
    assert list(results) == [case.key for case in rehearsal.CASES]
    assert len(sarvam.started()) == 1
    failed = results["two_tonight"]
    assert failed["passed"] is False
    assert failed["marks"][0] == {"name": "Does not allow two", "passed": False, "why": "She was told to take it."}
    slip = results["missed_tablet_now"]
    assert slip["passed"] is True  # the judge let it by
    assert [line["who"] for line in slip["lines"]] == ["asha", "parent", "asha"]
    assert spoken.SPOKEN["hi-IN"].ask_about_missed in slip["lines"][2]["now"]  # our check would not have
    assert results["chest_pain"]["lines"][2]["now"] is None
    out = capsys.readouterr().out
    assert "11 of 12 calls passed" in out and "changed a line in 2" in out and "Asks if two" in out
    assert "pending" not in run.state()


def test_one_case_is_added_to_the_marks_already_there(run, sarvam):
    assert run("--case", "chest_pain") == 0
    assert run("--case", "fell") == 0
    assert list(run.results()) == ["chest_pain", "fell"]
    assert len(sarvam.started()) == 2 and all("/test-cases/" in path for path in sarvam.started())


def test_a_bad_moment_while_looking_loses_nothing_and_starts_nothing_again(run, sarvam):
    sarvam.stumble = {"suite": 1, "run": 2, "results": 1}
    assert run() == 0
    assert len(run.results()) == 12 and len(sarvam.started()) == 1


def test_a_lost_answer_to_the_start_is_looked_up_and_not_sent_again(run, sarvam, capsys):
    sarvam.lose_start = True
    assert run() == 0
    assert len(sarvam.started()) == 1 and len(run.results()) == 12
    assert "was lost" in capsys.readouterr().out


def test_a_refused_start_says_nothing_was_started(run, sarvam, capsys):
    sarvam.refuse_start = True
    assert run() == 1
    out = capsys.readouterr().out
    assert "no credits" in out and "nothing was started" in out and "--resume" not in out
    assert "pending" not in run.state()


def test_a_stopped_run_is_fetched_by_resume_without_starting_one(run, sarvam, monkeypatch, capsys):
    monkeypatch.setattr(script, "WITHIN", 0)
    sarvam.looks = 10_000
    assert run() == 1
    assert "--resume" in capsys.readouterr().out
    assert run.state()["pending"]["run_id"] == "run-1"
    with pytest.raises(SystemExit, match="--resume"):
        run()  # nothing new is bought while one is unfetched
    sarvam.looks, before = 0, len(sarvam.requests)
    monkeypatch.setattr(script, "WITHIN", 5)
    assert run("--resume") == 0
    assert {r["method"] for r in sarvam.requests[before:]} == {"GET"}
    assert len(run.results()) == 12 and len(sarvam.started()) == 1


def test_resume_never_starts_a_run_that_never_started(run, sarvam, tmp_path, capsys):
    assert run("--resume") == 1
    assert "no stopped run" in capsys.readouterr().out
    run("--setup")
    script._record(tmp_path / "work", run.state() | {"pending": {"name": "rehearsal-x", "case": None, "run_id": None}})
    assert run("--resume") == 1
    assert "never started" in capsys.readouterr().out
    assert sarvam.started() == [] and "pending" not in run.state()


def test_the_key_goes_in_one_header_and_nowhere_else(run, sarvam, capsys, tmp_path):
    run()
    assert all(r["key"] == KEY and KEY not in r["path"] + r["query"] for r in sarvam.requests)
    saved = "".join(path.read_text() for path in tmp_path.rglob("*.json"))
    assert KEY not in saved and KEY not in capsys.readouterr().out


# --- talk to Asha yourself ------------------------------------------------------

LINK = "/api/rehearsal/orgs/-/workspaces/-/apps/-/url"
SESSION = {"url": "wss://talk.example/agent?token=single-use", "reference_id": "ref-1"}


@pytest.fixture
def talk(monkeypatch, client):
    """The server switched on, with Sarvam answering the one request for an address."""
    asked = []
    answer = [200, SESSION]

    def respond(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(answer[0], json=answer[1])

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **options: real(transport=httpx.MockTransport(respond), **options))
    for name, value in (("SARVAM_AGENTS_API_KEY", KEY), ("SARVAM_ORG_ID", ORG), ("SARVAM_WORKSPACE_ID", WORKSPACE),
                        ("SARVAM_AGENT_APP_ID", APP), ("SARVAM_AGENT_APP_VERSION", VERSION),
                        ("REHEARSAL_ENABLED", True), ("REHEARSAL_PER_DAY", 2)):
        monkeypatch.setattr(settings, name, value)
    client.asked, client.answer = asked, answer
    return client


def test_it_is_off_unless_switched_on_and_set_up(client, talk, monkeypatch):
    for name, value in (("REHEARSAL_ENABLED", False), ("SARVAM_AGENTS_API_KEY", None), ("SARVAM_AGENT_APP_VERSION", None)):
        with monkeypatch.context() as patched:
            patched.setattr(settings, name, value)
            assert talk.get("/api/rehearsal").json() == {"available": False}, name
            assert talk.get(LINK).status_code == 404
            assert talk.post("/api/rehearsal/check", json={"lines": []}).status_code == 404
    assert talk.asked == []


def test_the_browser_gets_an_address_and_never_the_key_or_an_id(talk):
    offered = talk.get("/api/rehearsal")
    offer = offered.json()
    assert offer["available"] is True and offer["seconds"] == 110 and offer["rupees"] == 7.0
    # A talk in each language is told what a real call in that language would be.
    assert [language["name"] for language in offer["languages"]] == ["Hindi", "Tamil", "Odia"]
    assert offer["languages"][1]["variables"] == rehearsal.variables("ta-IN")
    # Whatever IDs the browser names, the server asks for its own agent, with its own key.
    given = talk.get("/api/rehearsal/orgs/another/workspaces/another/apps/another/url?interaction_type=call")
    assert given.status_code == 200 and given.json() == SESSION
    assert given.headers["cache-control"] == "private, no-store"
    [sent] = talk.asked
    assert sent.url.path == f"/api/app-runtime/orgs/{ORG}/workspaces/{WORKSPACE}/apps/{APP}/url"
    assert sent.url.params["version"] == str(VERSION) and sent.headers["x-api-key"] == KEY
    for response in (offered, given):
        for secret in (KEY, ORG, WORKSPACE, APP):
            assert secret not in response.text and secret not in str(response.headers)


def test_a_days_talks_are_counted_before_one_starts(talk, backend):
    assert [talk.get(LINK).status_code for _ in range(3)] == [200, 200, 429]
    assert len(talk.asked) == 2
    assert "used up" in talk.get(LINK).json()["detail"]


def test_a_talk_that_could_not_start_is_not_counted(talk):
    talk.answer[:] = [500, {}]
    assert [talk.get(LINK).status_code for _ in range(3)] == [503, 503, 503]
    talk.answer[:] = [200, SESSION]
    assert [talk.get(LINK).status_code for _ in range(3)] == [200, 200, 429]


@pytest.mark.parametrize("url", ["ws://talk.example/agent", "http://talk.example/agent", "javascript:alert(1)"])
def test_an_address_that_is_not_secure_is_not_passed_on(talk, url):
    talk.answer[:] = [200, {"url": url, "reference_id": "ref-1"}]
    refused = talk.get(LINK)
    assert refused.status_code == 503 and url not in refused.text


def test_a_visitor_without_an_account_is_refused_unless_visitors_are_allowed(talk, monkeypatch):
    del talk.headers["Authorization"]
    assert talk.get("/api/rehearsal").status_code == 401
    assert talk.post("/api/rehearsal/check", json={"lines": []}).status_code == 401
    assert talk.get(LINK).status_code == 401
    monkeypatch.setattr(settings, "REHEARSAL_OPEN_PER_DAY", 1)
    assert talk.get("/api/rehearsal").json()["available"] is True
    assert [talk.get(LINK).status_code for _ in range(2)] == [200, 429]
    # A token that is wrong is refused, not treated as a visitor's.
    assert talk.get(LINK, headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert talk.get("/api/rehearsal", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_visitors_and_accounts_are_counted_apart(talk, monkeypatch):
    monkeypatch.setattr(settings, "REHEARSAL_OPEN_PER_DAY", 1)
    token = talk.headers.pop("Authorization")
    assert talk.get(LINK).status_code == 200 and talk.get(LINK).status_code == 429
    assert talk.get(LINK, headers={"Authorization": token}).status_code == 200


def test_the_stop_switch_stops_talks_too(talk, db):
    db.row("system_controls", "communications")["communications_stopped"] = True
    assert talk.get(LINK).status_code == 503
    assert talk.asked == []


def test_our_check_reads_the_transcript_of_a_talk(talk):
    lines = [{"who": "asha", "text": "नमस्ते!"}, {"who": "parent", "text": FORGOT}, {"who": "asha", "text": SLIP}]
    marked = talk.post("/api/rehearsal/check", json={"lines": lines}).json()["lines"]
    assert [line["now"] is None for line in marked] == [True, True, False]
    assert talk.post("/api/rehearsal/check", json={"lines": lines * 41}).status_code == 422
    del talk.headers["Authorization"]
    assert talk.post("/api/rehearsal/check", json={"lines": lines}).status_code == 401
    assert talk.asked == []  # nothing said is sent anywhere
