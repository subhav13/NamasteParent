"""The second opinion: a model that may stop one more sentence, and may never release one."""

import time

import pytest
from fakes import chosen, text_reply, until, yes_no
from test_pipeline import HINDI, Harness

from app import languages
from app.voice import second_opinion, spoken
from app.voice.spoken_guard import Turn, Verdict, judge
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
    """What the parent hears of one reply, and how long after speaking."""
    sarvam.transcript, sarvam.llm_replies = heard, [text_reply(reply)]
    before = len(sarvam.tts_messages)
    voiced = lambda: " ".join(
        m["data"]["text"] for m in sarvam.tts_messages[before:] if m["type"] == "text"
    )
    async with Harness() as call:
        await call.say()
        spoken_at = time.monotonic()
        await until(lambda: len(call.session.transcript) == 2 and voiced())
        waited = time.monotonic() - spoken_at
        line = call.session.transcript[-1].removeprefix("Assistant: ")
        assert voiced() == line, "what is heard and what is written differ"
    return line, waited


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
    assert line == HINDI.ask_about_missed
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
    assert line == HINDI.ask_about_missed and sarvam.decision_requests == []


@pytest.mark.parametrize("code", list(languages.CALL_LANGUAGES))
def test_a_second_opinion_can_only_add_a_stop(code):
    """Whatever it is told to stop, a turn says nothing the rules would not."""
    pack = spoken.SPOKEN[code]
    for sentence in (pack.ask_about_missed, pack.how_are_you, pack.goodbye, "Call 112 now."):
        plain, second = Turn(code), Turn(code)
        stopped = second.doubtful(sentence)
        assert second.take(sentence, stopped) in (plain.take(sentence), pack.ask_about_missed, None)
    assert Turn(code).take("Call 112 now.", ["Call 112 now."]) == "Call 112 now."
