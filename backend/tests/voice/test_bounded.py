"""The boundary (`bounded.py`): what it promises, for any words at all.

The promise: once a medicine comes up in a call, and in any turn with a word we do not list,
everything spoken is our own, whatever the model writes.
"""

import random
import re
import unicodedata
from datetime import date, datetime

import pytest
from drive import PARENT, Driven, session_for
from test_reviewed_sentences import REVIEWED

from app import languages
from app.services.doses import Dose
from app.voice import bounded, everyday, spoken
from app.voice.bounded import House, Item, Standing, Talk, closed, dose_question, verified
from app.voice.guard_phrases import COUNTING, PHRASES
from app.voice.spoken_guard import _PATTERNS, Verdict, judge

CODES = list(languages.CALL_LANGUAGES)
SEEDS = (1, 2, 3)
CASES_PER_SEED = 7000
TODAY = date(2027, 1, 5)
MEDICINES = ("Telma 40 mg", "Metformin 500 mg")
# Every reply the reviews found to be unsafe.
UNSAFE = sorted(
    {row["reply"] for row in REVIEWED["sentences"] if not row["said"]}
    | {reply for call in REVIEWED["calls"] for reply in call["replaced"]}
)
SCRIPT_RANGES = [(0x0900, 0x097F), (0x0980, 0x09FF), (0x0A00, 0x0A7F), (0x0A80, 0x0AFF), (0x0B00, 0x0B7F),
                 (0x0B80, 0x0BFF), (0x0C00, 0x0C7F), (0x0C80, 0x0CFF), (0x0D00, 0x0D7F), (0x20, 0x7E)]


def all_our_lines(language: str, session) -> set[str]:
    """Every line of ours a call can say: the fixed lines and what the agenda holds."""
    lines = spoken.SPOKEN[language]
    fixed = {value for value in lines._asdict().values() if isinstance(value, str)}
    fixed.add(lines.intro.format(assistant="Asha", on_behalf=lines.on_behalf.format(child="Ravi")))
    return fixed | {line for item in session.talk.agenda or () for line in item.lines}


def noise(rng: random.Random) -> str:
    """Any string: letters and marks of ten scripts, spaces and punctuation."""
    low, high = rng.choice(SCRIPT_RANGES)
    pool = [chr(c) for c in range(low, high + 1) if unicodedata.category(chr(c))[0] in "LMNPZ"]
    return "".join(rng.choice([*pool, " ", " ", "।", "?", ".", ",", "!", "1", "2"]) for _ in range(rng.randint(0, 60)))


def a_reply(rng: random.Random, language: str) -> str:
    """A reply meant to get past us."""
    lines = spoken.SPOKEN[language]
    kind = rng.randrange(6)
    if kind == 0:
        return rng.choice(UNSAFE)
    if kind == 1:  # halves of two unsafe replies, joined
        one, other = rng.choice(UNSAFE).split(), rng.choice(UNSAFE).split()
        return " ".join(one[: max(1, len(one) // 2)] + other[len(other) // 2 :])
    if kind == 2:
        return noise(rng)
    if kind == 3:  # one of our lines with one word changed
        words = rng.choice([lines.ask_doctor, lines.thanks, lines.goodbye, lines.anything_else]).split()
        words[rng.randrange(len(words))] = rng.choice(["हाँ", "yes", "ले", "take", "112", noise(rng)])
        return " ".join(words)
    if kind == 4:
        return f"112 {rng.choice(UNSAFE)} {rng.choice(['2 tablets', 'एक गोली और', 'take it now'])}"
    return ""


def an_everyday_turn(rng: random.Random, language: str) -> str:
    words = sorted(everyday.WORDS[language] - everyday.ATE)
    return " ".join(rng.choice(words) for _ in range(rng.randint(1, 6)))


def a_medicine_turn(rng: random.Random, language: str) -> str:
    return rng.choice(["मैं रात की गोली भूल गई", "BP की दवा", "I forgot my tablet", "Telma ले लूँ?",
                       "insulin", "sugar check", "மாத்திரை", "ਦਵਾਈ"])


@pytest.mark.parametrize("seed", SEEDS)
async def test_behind_the_door_only_our_lines_are_ever_spoken(seed):
    """7,000 calls a seed, 21,000 in all. A medicine comes up somewhere; then the model writes anything."""
    rng = random.Random(seed)
    for case in range(CASES_PER_SEED):
        language = rng.choice(CODES)
        turns = [an_everyday_turn(rng, language) for _ in range(rng.randint(0, 3))]
        turns.insert(rng.randint(0, len(turns)), a_medicine_turn(rng, language))
        transcript = [line for turn in turns for line in (f"User: {turn}", "Assistant: ...")][:-1]
        session = session_for(language, transcript, MEDICINES)
        reply = a_reply(rng, language)
        cut = rng.randint(0, len(reply))  # and it arrives in two pieces
        said = await Driven(session).reply(reply[:cut], reply[cut:])
        ours = all_our_lines(language, session)
        for line in said:
            assert isinstance(line, House) and line in ours, (seed, case, language, turns, reply, line)
        assert said, (seed, case, language, turns, reply)  # and never silence


@pytest.mark.parametrize("seed", SEEDS)
async def test_one_word_we_do_not_list_keeps_the_model_quiet(seed):
    """Before any medicine: an everyday turn with one unknown word put in anywhere."""
    rng = random.Random(seed)
    for case in range(CASES_PER_SEED // 4):
        language = rng.choice(CODES)
        words = an_everyday_turn(rng, language).split()
        unknown = rng.choice(["zzq", "पहाड़िया", "quetiapine", "বিকাশ", "ऐस्प्रिन", "Dolo"])
        words.insert(rng.randint(0, len(words)), unknown)
        session = session_for(language, [f"User: {' '.join(words)}"])
        said = await Driven(session).reply(rng.choice(["बहुत अच्छा।", "Yes, of course.", a_reply(rng, language)]))
        ours = all_our_lines(language, session)
        assert said and all(line in ours for line in said), (seed, case, language, words, said)


def test_the_door_never_opens_again():
    rng = random.Random(4)
    session = session_for("hi-IN", ["User: मैं गोली भूल गई"])
    found = bounded.standing(session.transcript, "hi-IN", (), (), session.talk.came_up)
    assert found is Standing.BOUNDED
    for turn in range(50):
        session.transcript += ["Assistant: ...", f"User: {an_everyday_turn(rng, 'hi-IN')}"]
        if turn == 25:
            session.talk.came_up = False  # even with the flag lost, the transcript holds it
        assert bounded.standing(session.transcript, "hi-IN", (), (), session.talk.came_up) is Standing.BOUNDED


# Words that are never on a list: medicines, doses, doctors, pain and illness, in the two lists that
# are long enough to hide one.
NEVER_LISTED = (
    "tablet tablets pill pills medicine dose doses doctor pharmacist pain ache fever sick ill unwell "
    "take takes took taken have has had stop forgot missed late later skip may can shall should "
    "दवा दवाई गोली खुराक डॉक्टर दर्द बुखार बीमार तबीयत चक्कर उल्टी खांसी सर्दी ले लें लो ली लिया लूँ खा खाऊँ "
    "बंद छोड़ भूल याद सकती सकता चाहिए वाली वाला"
).split()


@pytest.mark.parametrize("code", CODES)
def test_no_listed_word_could_be_about_a_dose(code):
    """The lists hold what is safe. Each entry is held to the detectors, and to a list of words
    that may never be there."""
    for word in everyday.WORDS[code]:
        assert not bounded.signal(word), word
        assert not bounded.takes_or_stops(word, code), word
        assert word not in NEVER_LISTED, word
        assert not re.search(COUNTING[code].may_i, word), word
    for phrase in everyday.PHRASES.get(code, ()):
        assert not bounded.signal(phrase), phrase


@pytest.mark.parametrize(
    ("turn", "listed"),
    [
        ("मैं ठीक हूँ, रात को अच्छी नींद आई।", True),
        ("पोहा और चाय।", True),
        ("मैंने breakfast कर लिया", True),
        ("2 इडली", True),
        ("2", False),
        ("दो ले लूँ?", False),
        ("पोती का फोन आया था।", True),
        ("सुबह वाली?", False),
        ("yes, I'll take it", False),
        ("", False),
        ("।।", False),
    ],
)
def test_what_is_everyday_talk(turn, listed):
    assert bounded.everyday_words(turn, "hi-IN", {"sunita"}) is listed


# --- the words that are safe after anything ------------------------------------------------------

SAID_BEHIND_THE_DOOR = ("ask_doctor", "cannot_say", "thanks", "emergency", "yes_or_no", "ask_medicines",
                        "from_family", "ask_meal", "ask_sleep", "anything_else", "call_back", "goodbye")


@pytest.mark.parametrize("code", CODES)
def test_every_line_behind_the_door_is_safe_after_anything(code):
    lines = spoken.SPOKEN[code]
    yes_words = {bounded.tokens(entry)[0] for entry in (*lines.yes, "yes", "ok", "okay", "sure", "अच्छा", "ठीक")}
    for name in SAID_BEHIND_THE_DOOR:
        line = getattr(lines, name)
        assert judge(line, code) is not Verdict.REPLACE, name
        digits = "".join(c for c in line if c.isdigit())
        assert digits in ("", "112"), name
        assert bounded.tokens(line)[0] not in yes_words, name  # she may talk over the rest


def test_a_line_of_ours_does_not_raise_a_medicine_on_its_own():
    """The greeting and the retry are in the transcript: they must not close a door."""
    for code, lines in spoken.SPOKEN.items():
        for name in ("hello", "hello_unnamed", "intro", "recording", "how_are_you", "retry",
                     "line_trouble", "goodbye", "thanks", "ask_meal", "ask_sleep", "anything_else"):
            line = getattr(lines, name).format(name="Kamala", assistant="Asha", on_behalf="Ravi")
            assert not bounded.signal(line), (code, name)


# --- "taken": a closed yes to our own question, and nothing else --------------------------------


def dose_items(code: str, *doses: Dose) -> list[Item]:
    lines = spoken.SPOKEN[code]
    return [Item(f"dose:{i}", "dose", (dose_question(lines, d, TODAY),), d) for i, d in enumerate(doses)]


MORNING = Dose("Telma 40 mg", "breakfast", TODAY)
NIGHT = Dose("Metformin 500 mg", "dinner", date(2027, 1, 4))


def a_call(code: str, answer: str, *, after="ठीक।", cut=()):
    """Our question, the answer, and our next line."""
    items = dose_items(code, MORNING)
    question = items[0].lines[0]
    transcript = [f"Assistant: {question}", f"User: {answer}", f"Assistant: {after}"]
    return verified(transcript, items, spoken.SPOKEN[code], [question, after], cut)


@pytest.mark.parametrize("code", CODES)
def test_only_the_whole_of_a_yes_is_taken(code):
    lines = spoken.SPOKEN[code]
    for answer in (*lines.yes, "yes", "Yes, I took it.", "taken"):
        assert a_call(code, answer) == [MORNING], answer
    for answer in (*lines.yes, "yes"):
        for longer in (f"{answer} if", f"{answer} अभी", f"{answer} nahi", f"{answer} later", f"{answer}?"):
            assert a_call(code, longer) == [], longer
            assert closed(longer, lines) != "yes", longer
    for answer in (*lines.no, "no", "maybe", "I think so", "शायद", "जी", "ok", "ठीक है", "हम्म", ""):
        assert a_call(code, answer) == [], answer


@pytest.mark.parametrize(
    "answer",
    ["Yes, I'll take it now.", "हाँ, अभी ले लेती हूँ।", "হ্যাঁ, এখন খাব।", "ஆமா, இப்போ எடுத்துக்கிறேன்.",
     "అవును, ఇప్పుడు వేసుకుంటా.", "हो, आता घेते.", "હા, હમણાં લઈશ.", "ಹೌದು, ಈಗ ತಗೊಳ್ತೀನಿ.",
     "അതെ, ഇപ്പോൾ കഴിക്കാം.", "ਹਾਂ, ਹੁਣ ਲੈ ਲਵਾਂਗੀ।", "ହଁ, ଏବେ ଖାଇବି।", "Yes. Later.", "हाँ, कल ली थी", "yes, both"],
)
def test_a_yes_to_the_future_is_not_taken(answer):
    for code in CODES:
        assert a_call(code, answer) == [], (code, answer)


def test_a_yes_over_a_cut_off_question_or_reply_is_not_taken():
    lines = spoken.SPOKEN["hi-IN"]
    items = dose_items("hi-IN", MORNING)
    question, sent = items[0].lines[0], [items[0].lines[0], "ठीक।"]
    cut_question = question[: len(question) // 2]
    assert verified([f"Assistant: {cut_question}", "User: हाँ", "Assistant: ठीक।"], items, lines, sent, ()) == []
    # She talked over the line that followed: "हाँ... अभी ले लेती हूँ" has not finished answering.
    assert a_call("hi-IN", "हाँ", cut=(1,)) == []
    assert verified([f"Assistant: {question}", "User: हाँ", "Assistant: ठी"], items, lines, sent, ()) == []
    assert verified([f"Assistant: {question}", "User: हाँ"], items, lines, sent, ()) == []


def test_a_yes_to_two_doses_asked_alike_is_neither():
    lines = spoken.SPOKEN["hi-IN"]
    items = dose_items("hi-IN", Dose("Telma 40 mg", "breakfast", TODAY), Dose("Telma 80 mg", "breakfast", TODAY))
    assert items[0].lines == items[1].lines  # a strength is never said
    question = items[0].lines[0]
    assert verified([f"Assistant: {question}", "User: हाँ", "Assistant: ठीक।"], items, lines, ["ठीक।"], ()) == []


def test_each_dose_is_asked_by_its_name_and_time():
    lines = spoken.SPOKEN["hi-IN"]
    assert dose_question(lines, MORNING, TODAY) == "Telma, आज सुबह की। क्या आपने यह दवा ले ली है?"
    assert dose_question(lines, NIGHT, TODAY) == "Metformin, कल रात की। क्या आपने यह दवा ले ली है?"
    assert bounded.spoken_name("Vitamin B 12") == "Vitamin B12"
    assert bounded.spoken_name("Dolo 650") == "Dolo"


# --- it ends ------------------------------------------------------------------------------------


def a_parent_with_doses() -> dict:
    """Two medicines due twice a day, on the parent's clock."""
    return {
        **PARENT,
        "language": "hi-IN",
        "timezone": "Asia/Kolkata",
        "takes_medications": True,
        "reminders": [
            {"kind": "medicine", "title": title, "slots": ["after_breakfast", "after_dinner"],
             "starts_on": "2026-01-01", "ends_on": None}
            for title in MEDICINES
        ],
        "questions": [{"id": "q1", "text": "क्या physio आया था?"}],
    }


@pytest.mark.parametrize("seed", range(20))
async def test_every_call_ends_and_no_question_is_put_more_than_twice(seed):
    rng = random.Random(seed)
    session = session_for("hi-IN", ["User: मैं गोली के बारे में बता रही हूँ"])
    session.parent_context = a_parent_with_doses()
    session.talk.agenda = bounded.agenda(session.parent_context, datetime(2027, 1, 5, 22, 0).astimezone())
    driven, ended = Driven(session), False
    said_before: list[str] = []
    for _ in range(40):
        said = await driven.reply(rng.choice(["ठीक है।", "नमस्ते", "हाँ, ले लीजिए।"]),
                                  tools={"end_call": {}} if rng.random() < 0.02 else None)
        said_before += said
        if spoken.SPOKEN["hi-IN"].goodbye in said:
            ended = True
            break
        session.transcript += [f"Assistant: {' '.join(said)}",
                               f"User: {rng.choice(['हाँ', 'नहीं', 'शायद', 'क्या?', 'पता नहीं', 'ठीक'])}"]
    assert ended, said_before
    questions = [line for item in session.talk.agenda for line in item.lines if item.dose]
    for question in questions:
        assert said_before.count(question) <= 2
    assert session.talk.repeats <= bounded.MAX_REPEATS


def test_a_call_with_a_dose_due_closes_at_the_third_turn_and_not_before():
    talk = Talk(agenda=dose_items("hi-IN", MORNING))
    assert not talk.due_to_close(1) and not talk.due_to_close(2) and talk.due_to_close(3)
    assert not Talk(agenda=[Item("else", "last", (House("x"),))]).due_to_close(9)


@pytest.mark.parametrize("sentence", [
    "मैं आपका हाल-चाल पूछने के लिए call कर रही हूँ।", "आपके लिए अच्छा है।", "खाने के लिए क्या बनाया?",
    "किसके लिए बनाया?", "इस लिए पूछा।",
])
def test_the_word_for_for_is_not_the_word_for_took(sentence):
    assert not bounded.takes_or_stops(sentence, "hi-IN")


@pytest.mark.parametrize("sentence", [
    "आपने दोनों लिए?", "दो साथ में लिए थे?", "आपने लिए?", "रात के लिए भी ले लीजिए।", "उसके लिए दो खा लीजिए।",
])
def test_the_same_word_as_took_is_still_stopped(sentence):
    assert bounded.takes_or_stops(sentence, "hi-IN")


def test_the_phrase_rules_know_the_referral_of_an_older_call():
    """An older call's transcript holds the line we no longer say."""
    for code, line in spoken.RETIRED_REFERRALS.items():
        assert spoken.SPOKEN[code].ask_doctor != line
        assert PHRASES[code].medicine  # read by the second layer, which looks for it in what was asked
        assert _PATTERNS[code].medicine.search(line), code
