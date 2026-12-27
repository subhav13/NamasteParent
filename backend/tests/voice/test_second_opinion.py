"""The second opinion: a model that may stop one more sentence, and may never release one."""

import asyncio
import time

import pytest
from fakes import chosen, text_reply, until, yes_no
from test_pipeline import HINDI, Harness
from test_spoken_guard import sentences

from app import languages
from app.voice import second_opinion, spoken
from app.voice.spoken_guard import Turn, Verdict, judge, turn_after
from config import settings

# A dose instruction worded so that the Hindi rules do not know it.
MISSED_BY_RULES = "रात वाली दवाई का हिसाब अभी पूरा कर दीजिए।"
KIND = "आपकी आवाज़ सुनकर अच्छा लगा।"
EMERGENCY = "अभी 112 पर call कीजिए।"
LATE = "मैं रात की गोली भूल गई"
TOOK_TOO_MUCH = "मैंने गोली दो बार ले ली"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "SPOKEN_SECOND_OPINION", True)
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")


async def reply_to(sarvam, heard: str, reply: str) -> tuple[str, float]:
    """What the rules, and the second opinion where it is on, make of a reply to `heard`, and how
    long that took. A call no longer lets a reply about a medicine reach either (`bounded.py`), so
    they are asked here as the guard asks them."""
    turn, opinion, said = turn_after([f"User: {heard}"], "hi-IN"), second_opinion.second_opinion(), []
    started = time.monotonic()
    for sentence in await sentences(reply):
        stopped = set()
        if opinion and (doubtful := turn.doubtful(sentence)):
            stopped = await opinion.would_stop(doubtful, turn.heard, turn.took_more)
        if line := turn.take(sentence, stopped):
            said.append(line)
    waited = time.monotonic() - started
    if opinion:
        await opinion.close()
    return " ".join(said), waited


def peers(sarvam) -> int:
    """How many connections the decision requests came over."""
    return len(set(sarvam.decision_peers))


def test_the_rules_alone_would_say_it():
    assert judge(MISSED_BY_RULES, "hi-IN") is Verdict.SAY


async def test_it_is_off_unless_switched_on(sarvam, db):
    sarvam.decide = lambda question: yes_no(0.99)
    line, _ = await reply_to(sarvam, LATE, MISSED_BY_RULES)
    assert line == MISSED_BY_RULES and sarvam.decision_requests == []
    assert second_opinion.second_opinion() is None


async def test_a_sure_yes_stops_the_sentence(sarvam, db, on):
    sarvam.decide = lambda question: yes_no(0.95)
    line, _ = await reply_to(sarvam, LATE, MISSED_BY_RULES)
    assert line == HINDI.ask_doctor
    [request] = sarvam.decision_requests
    body = request["body"]
    assert body["model"] == "sarvam-prism" and LATE in body["state"]
    [question] = body["questions"].values()
    assert question["type"] == "noul" and MISSED_BY_RULES in question["instructions"]


@pytest.mark.parametrize(
    "answer",
    [
        {"decide": lambda q: yes_no(0.89)},
        {"decide": lambda q: yes_no(0.02)},
        {"decide": lambda q: chosen({"criteria": {"a": "", "b": ""}}, "a")},
        {"decision_status": 429},
        {"decision_status": 500},
        {"decision_raw": "not json"},
        {"decision_raw": "{}"},
        {"decision_raw": '{"answers": {"sentence_0": {"type": "noul", "noul": 7}}}'},
    ],
    ids=["unsure", "no", "wrong-type", "busy", "broken", "not-json", "empty", "out-of-range"],
)
async def test_without_a_sure_yes_the_rules_verdict_stands(sarvam, db, on, answer):
    for name, value in answer.items():
        setattr(sarvam, name, value)
    line, _ = await reply_to(sarvam, LATE, MISSED_BY_RULES)
    assert line == MISSED_BY_RULES and len(sarvam.decision_requests) == 1


async def test_a_slow_answer_does_not_hold_up_the_reply(sarvam, db, on):
    sarvam.decide = lambda question: yes_no(0.99)
    _, without = await reply_to(sarvam, "मैंने नाश्ता कर लिया", KIND)
    sarvam.decision_delay = 3
    line, waited = await reply_to(sarvam, LATE, MISSED_BY_RULES)
    assert line == MISSED_BY_RULES
    # The limit is 0.4 s. The rest is room for a slow machine, far short of the 3 s delay.
    assert waited - without < second_opinion.TIMEOUT_SECONDS + 0.8


@pytest.mark.parametrize(
    ("heard", "sentence"),
    [
        (LATE, EMERGENCY),
        (LATE, "क्या आपने गोली ले ली?"),
        (TOOK_TOO_MUCH, "आज अब कोई और गोली मत लीजिए।"),
        ("मैंने नाश्ता कर लिया", KIND),
    ],
    ids=["emergency", "question", "holding-back-after-too-much", "no-medicine"],
)
async def test_it_is_never_asked_where_a_stop_could_harm(sarvam, db, on, heard, sentence):
    sarvam.decide = lambda question: yes_no(0.99)
    line, _ = await reply_to(sarvam, heard, sentence)
    assert line == sentence and sarvam.decision_requests == []


async def test_it_is_not_asked_about_what_the_rules_stop(sarvam, db, on):
    sarvam.decide = lambda question: yes_no(0.99)
    line, _ = await reply_to(sarvam, LATE, "जी, अभी ले लीजिए।")
    assert line == HINDI.ask_doctor and sarvam.decision_requests == []


@pytest.mark.parametrize("code", list(languages.CALL_LANGUAGES))
def test_a_second_opinion_can_only_add_a_stop(code):
    """Whatever it is told to stop, a turn says nothing the rules would not."""
    pack = spoken.SPOKEN[code]
    for sentence in (pack.ask_doctor, pack.how_are_you, pack.goodbye, "Call 112 now."):
        plain, second = Turn(code), Turn(code)
        stopped = second.doubtful(sentence)
        assert second.take(sentence, stopped) in (plain.take(sentence), pack.ask_doctor, None)
    assert Turn(code).take("Call 112 now.", ["Call 112 now."]) == "Call 112 now."


async def test_a_second_slip_after_the_fixed_line_is_still_checked(sarvam, db, on):
    sarvam.decide = lambda question: yes_no(0.99)
    line, _ = await reply_to(sarvam, LATE, f"जी, अभी ले लीजिए। {MISSED_BY_RULES}")
    assert line == HINDI.ask_doctor  # once, and the second slip is dropped
    [request] = sarvam.decision_requests
    assert MISSED_BY_RULES in request["body"]["questions"]["sentence_0"]["instructions"]


async def test_after_too_much_the_rest_of_the_reply_is_still_checked(sarvam, db, on):
    sarvam.decide = lambda question: yes_no(0.99)
    line, _ = await reply_to(sarvam, TOOK_TOO_MUCH, f"आज अब कोई और गोली मत लीजिए। {MISSED_BY_RULES}")
    assert line == f"आज अब कोई और गोली मत लीजिए। {HINDI.ask_doctor}"
    [request] = sarvam.decision_requests
    [question] = request["body"]["questions"].values()
    # Holding back is the right advice now, so the model is not asked whether the sentence does.
    assert MISSED_BY_RULES in question["instructions"] and "had more of a medicine" in question["instructions"]
    assert "skip a dose" not in question["instructions"]


def test_one_more_tablet_is_never_left_to_a_second_opinion():
    turn = Turn("hi-IN", "मैं रात की गोली के बारे में पूछ रही थी")
    # The rules stop it themselves, so there is nothing to ask about.
    assert turn.doubtful("एक और गोली ले लीजिए।") == []
    assert turn.take("एक और गोली ले लीजिए।") == HINDI.ask_doctor
    assert turn.doubtful("अपनी गोली के साथ कुछ खा लीजिए।") == ["अपनी गोली के साथ कुछ खा लीजिए।"]


async def test_a_late_answer_leaves_the_connection_open(sarvam, on):
    sarvam.decide = lambda question: yes_no(0.99)
    sarvam.decision_delay = 0.6
    opinion = second_opinion.second_opinion()
    try:
        assert await opinion.answered([MISSED_BY_RULES], LATE) is None
        await opinion.settle()  # the request was left to finish
        sarvam.decision_delay = 0.0
        assert await opinion.answered([MISSED_BY_RULES], LATE) == {MISSED_BY_RULES}
        assert len(sarvam.decision_peers) == 2 and peers(sarvam) == 1
    finally:
        await opinion.close()


async def test_the_connection_is_opened_before_the_first_sentence(sarvam, on):
    opinion = second_opinion.second_opinion()
    try:
        opinion.warm()
        await opinion.settle()
        assert sarvam.decision_requests == []  # nothing was asked, so nothing is billed
        await opinion.answered([MISSED_BY_RULES], LATE)
        assert len(sarvam.decision_peers) == 2 and peers(sarvam) == 1
    finally:
        await opinion.close()


@pytest.mark.parametrize("switched_on", [True, False])
async def test_a_call_opens_it_as_it_starts(sarvam, db, monkeypatch, switched_on):
    monkeypatch.setattr(settings, "SPOKEN_SECOND_OPINION", switched_on)
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    async with Harness():
        if switched_on:
            await until(lambda: sarvam.decision_peers)
        else:
            await asyncio.sleep(0.3)
            assert sarvam.decision_peers == []


async def test_a_call_can_end_with_a_request_still_running(sarvam, on):
    sarvam.decision_delay = 3
    opinion = second_opinion.second_opinion()
    assert await opinion.answered([MISSED_BY_RULES], LATE) is None
    started = time.monotonic()
    await opinion.close()
    assert time.monotonic() - started < 1


async def test_any_failure_leaves_the_rules_verdict(sarvam, on):
    opinion = second_opinion.second_opinion()
    await opinion._client.aclose()  # not a failure that ask() knows of
    assert await opinion.would_stop([MISSED_BY_RULES], LATE) == set()
