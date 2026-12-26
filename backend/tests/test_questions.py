"""The family's own questions: the gate, the routes, what a call is given and what comes back.

Dictate is stood in for here; `test_dictation.py` holds its request to Sarvam's published API.
"""

import json

import httpx
import pytest
from conftest import OTHER_USER_ID

from app import database
from app.services import dictation, evidence, post_call, questions, translation
from app.voice.agent import _load_parent_context
from app.voice.prompts import build_system_prompt
from config import settings

# What a family member might say or type that names a medicine, a dose or a treatment.
REFUSED = {
    "en-IN": [
        "Did you take your BP one?",
        "Are you still on Telma?",
        "Did you skip the sugar tablet?",
        "Take something for the pain",
        "How much insulin now?",
        "Is 500 mg fine?",
        "Did you have the dolo?",
        "Did the doctor change your medicines?",
        "When is your operation?",
        "Subah ki goli kha li?",
    ],
    "hi-IN": ["क्या आपने दवा ली?", "BP की गोली खाई?", "शुगर का इंजेक्शन लगा?", "घुटने पर मलहम लगाया?"],
    "bn-IN": ["ওষুধ খেয়েছ?", "সিরাপটা শেষ হয়েছে?"],
    "ta-IN": ["மாத்திரை சாப்பிட்டீங்களா?", "மருந்து வாங்கினீங்களா?"],
    "te-IN": ["మందు వేసుకున్నారా?", "మాత్రలు ఉన్నాయా?"],
    "mr-IN": ["औषध घेतलं का?", "गोळ्या संपल्या का?"],
    "gu-IN": ["દવા લીધી?", "ગોળી ખાધી?"],
    "kn-IN": ["ಮಾತ್ರೆ ತಗೊಂಡ್ರಾ?", "ಔಷಧಿ ತರಿಸಿದ್ರಾ?"],
    "ml-IN": ["ഗുളിക കഴിച്ചോ?", "മരുന്ന് വാങ്ങിയോ?"],
    "pa-IN": ["ਦਵਾਈ ਖਾਧੀ?", "ਗੋਲੀ ਲਈ ਸੀ?"],
    "od-IN": ["ଔଷଧ ଖାଇଲେ?", "ଇଞ୍ଜେକ୍ସନ ନେଲେ?"],
}
# What a family member asks a parent about their day. None of it may be refused.
ALLOWED = {
    "en-IN": [
        "Did the physio come?",
        "Did the doctor ring you back?",
        "Is your knee better today?",
        "Did you water the plants?",
        "Will Meena visit in April?",
        "Did you eat the mangoes I sent?",
        "Did you check your BP reading?",
        "Did the hospital send the report?",
    ],
    "hi-IN": ["क्या physio आया था?", "आज पार्क गईं क्या?", "घुटना कैसा है?", "दवाखाने से फ़ोन आया?"],
    "bn-IN": ["ফিজিও এসেছিল?", "আজ হাঁটতে গিয়েছিলে?"],
    "ta-IN": ["physio வந்தாங்களா?", "இன்னைக்கு நடக்கப் போனீங்களா?"],
    "te-IN": ["physio వచ్చారా?", "ఈ రోజు నడకకు వెళ్ళారా?"],
    "mr-IN": ["physio आले होते का?", "आज फिरायला गेलात का?"],
    "gu-IN": ["physio આવ્યા હતા?", "આજે ચાલવા ગયા હતા?"],
    "kn-IN": ["physio ಬಂದಿದ್ರಾ?", "ಇವತ್ತು ವಾಕಿಂಗ್ ಹೋಗಿದ್ರಾ?"],
    "ml-IN": ["physio വന്നോ?", "ഇന്ന് നടക്കാൻ പോയോ?"],
    "pa-IN": ["physio ਆਇਆ ਸੀ?", "ਅੱਜ ਸੈਰ ਕੀਤੀ?"],
    "od-IN": ["physio ଆସିଥିଲେ?", "ଆଜି ବୁଲିବାକୁ ଯାଇଥିଲେ?"],
}


def test_every_language_is_tried():
    from app import languages

    assert set(REFUSED) == set(ALLOWED) == set(languages.READING_LANGUAGES)


@pytest.mark.parametrize("text", [t for texts in REFUSED.values() for t in texts])
def test_a_medicine_a_dose_or_a_treatment_is_refused(text):
    assert questions.mentions_medicine(text, [])


@pytest.mark.parametrize("text", [t for texts in ALLOWED.values() for t in texts])
def test_a_question_about_their_day_is_not(text):
    assert not questions.mentions_medicine(text, ["Metformin", "BP tablet", "Telma 40"])


@pytest.mark.parametrize(
    "text, medicine",
    [
        ("Is the Cardace finished?", "Cardace 5"),
        ("Kya Kardace li?", "Cardace 5"),  # spelled as it was heard
        ("Is the glim e piride there?", "Glimepiride 2 mg"),
        ("Did you buy the Rosuvas?", "Rosuvas"),
        ("क्या कार्डेस ली?", "कार्डेस"),
    ],
)
def test_a_confirmed_medicine_is_known_by_its_name(text, medicine):
    assert questions.mentions_medicine(text, [medicine])


def test_a_brand_nobody_confirmed_can_pass():
    """The known limit, stated on screen and in the README: no list knows every brand."""
    assert not questions.mentions_medicine("Did you stop Cardace?", [])


def test_the_reason_gives_a_way_forward():
    assert questions.reason("female") == (
        "Asha never passes on advice about medicines. Ring her, or ask the doctor."
    )
    assert "Ring him," in questions.reason("male")
    assert "Ring them," in questions.reason(None)


@pytest.fixture
def parent(add_parent):
    return add_parent(name="Sunita", child_name="Anu", gender="female")


def url(parent, rest: str = "") -> str:
    return f"/api/parents/{parent['id']}/questions{rest}"


def ask(client, parent, text: str, **values):
    return client.post(url(parent), json={"text": text, "language": "en-IN", **values})


def listed(client, parent) -> list[dict]:
    return client.get(url(parent)).json()


def confirm_medicine(db, parent, title: str):
    document = db.add(
        "prescriptions",
        {"parent_id": parent["id"], "kind": "prescription", "status": "confirmed"},
    )
    db.add(
        "care_reminders",
        {
            "parent_id": parent["id"], "prescription_id": document["id"], "kind": "medicine",
            "title": title, "slots": ["after_breakfast"], "starts_on": "2026-01-01",
        },
    )  # fmt: skip


def test_a_typed_question_is_kept_and_listed(client, parent):
    saved = ask(client, parent, "  Did the   physio come?  ")
    assert saved.status_code == 201
    question = saved.json()
    assert question["text"] == "Did the physio come?" and question["language"] == "en-IN"
    assert question["status"] == "waiting" and question["next"] and question["refused"] is None
    assert [q["id"] for q in listed(client, parent)] == [question["id"]]


def test_a_question_that_names_a_tablet_is_not_saved(client, parent, db):
    refused = ask(client, parent, "Did you take the BP tablet?")
    assert refused.status_code == 422
    assert refused.json()["detail"].endswith("Ring her, or ask the doctor.")
    assert db.rows("family_questions") == []


def test_what_was_heard_is_checked_as_well_as_what_was_cleaned(client, parent, db):
    refused = ask(client, parent, "Did you sleep?", heard="um goli kha li kya aur so gayin")
    assert refused.status_code == 422 and db.rows("family_questions") == []


@pytest.mark.parametrize("text", ["", "   ", "x" * 201, "a\x00b"])
def test_an_empty_or_unreadable_question_is_not_saved(client, parent, text):
    assert ask(client, parent, text).status_code == 422


def test_a_call_takes_the_two_that_have_waited_longest(client, parent, db):
    for number in range(4):
        assert ask(client, parent, f"Question {number}?").status_code == 201
    assert [(q["text"], q["next"]) for q in listed(client, parent)] == [
        ("Question 3?", False),
        ("Question 2?", False),
        ("Question 1?", True),
        ("Question 0?", True),
    ]
    full = ask(client, parent, "One more?")
    assert full.status_code == 409 and full.json()["detail"] == questions.FULL


def test_a_medicine_confirmed_later_holds_the_question_back(client, parent, db):
    ask(client, parent, "Is the Cardace finished?")
    ask(client, parent, "Did the physio come?")
    confirm_medicine(db, parent, "Cardace")
    held, passing = reversed(listed(client, parent))
    assert held["refused"].startswith("Asha never passes on advice") and not held["next"]
    assert passing["next"] and passing["refused"] is None


def test_a_question_can_be_removed(client, parent):
    question = ask(client, parent, "Did the physio come?").json()
    assert client.delete(url(parent, f"/{question['id']}")).status_code == 204
    assert listed(client, parent) == []


def test_only_ones_own_parent(client, add_parent):
    theirs = add_parent(user_id=OTHER_USER_ID)
    assert client.get(url(theirs)).status_code == 403
    assert ask(client, theirs, "Did the physio come?").status_code == 403
    assert client.post(url(theirs, "/note?language=en-IN"), content=b"x").status_code == 403
    assert client.delete(url(theirs, "/anything")).status_code == 403


def characters_used() -> list[int]:
    rows = database.table("translation_usage").select("*").execute().data
    return [row["characters"] for row in rows]


AUDIO = b"\x1aE\xdf\xa3" + bytes(400)
HEADERS = {"content-type": "audio/webm;codecs=opus"}


@pytest.fixture
def heard(monkeypatch):
    """A stand-in for Dictate: what it was sent, and what it answers."""
    server = type("Server", (), {})()
    server.calls, server.error = [], None
    server.answer = dictation.Heard(
        transcript="uh did the physio um come",
        text="Did the physio come?",
        changed=[("Sunitha", "Sunita")],
        questions=["Did the physio come?"],
    )

    async def dictate(audio, media_type, language, names):
        server.calls.append((audio, media_type, language, names))
        if server.error:
            raise dictation.DictationFailed(server.error)
        return server.answer

    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(dictation, "dictate", dictate)
    return server


def send(client, parent, audio=AUDIO, headers=HEADERS, language="en-IN"):
    return client.post(url(parent, f"/note?language={language}"), content=audio, headers=headers)


def test_a_voice_note_is_heard_and_nothing_is_kept(client, parent, db, heard):
    confirm_medicine(db, parent, "Cardace")
    answer = send(client, parent)
    assert answer.status_code == 200
    assert answer.json() == {
        "transcript": "uh did the physio um come",
        "text": "Did the physio come?",
        "changed": [{"heard": "Sunitha", "wrote": "Sunita"}],
        "questions": ["Did the physio come?"],
        "refused": None,
    }
    [(audio, media_type, language, names)] = heard.calls
    assert (audio, media_type, language) == (AUDIO, "audio/webm", "en-IN")
    assert names == ["Sunita", "Anu", "Cardace"]
    assert db.rows("family_questions") == []
    [used] = characters_used()
    assert used == dictation.CHARGE_CHARS


def test_a_note_about_a_medicine_offers_no_question(client, parent, heard):
    heard.answer = dictation.Heard(
        transcript="ask her if she took the goli",
        text="Did you take the tablet?",
        changed=[],
        questions=["Did you sleep well?"],
    )
    answer = send(client, parent).json()
    assert answer["questions"] == [] and answer["refused"].endswith("ask the doctor.")
    assert answer["transcript"] == "ask her if she took the goli"


@pytest.mark.parametrize(
    "audio, headers, status",
    [
        (AUDIO, {"content-type": "text/plain"}, 415),
        (b"", HEADERS, 422),
        (bytes(dictation.MAX_BYTES + 1), HEADERS, 413),
    ],
)
def test_what_cannot_be_a_note_is_not_sent(client, parent, heard, db, audio, headers, status):
    assert send(client, parent, audio, headers).status_code == status
    assert heard.calls == [] and characters_used() == []


def test_without_a_key_a_note_is_refused_and_typing_still_works(client, parent, monkeypatch):
    monkeypatch.setattr(settings, "SARVAM_API_KEY", None)
    refused = send(client, parent)
    assert refused.status_code == 503 and refused.json()["detail"] == dictation.NOT_SET_UP
    assert ask(client, parent, "Did the physio come?").status_code == 201


def test_over_the_days_allowance_nothing_is_sent(client, parent, heard, monkeypatch):
    monkeypatch.setattr(settings, "MAX_DAILY_TRANSLATED_CHARS_PER_USER", dictation.CHARGE_CHARS)
    assert send(client, parent).status_code == 200
    over = send(client, parent)
    assert over.status_code == 429 and over.json()["detail"] == questions.NOTES_USED_UP
    assert over.json()["detail"] != translation.LIMIT_REACHED and len(heard.calls) == 1


def test_a_note_dictate_could_not_read_says_so(client, parent, heard):
    heard.error = dictation.BUSY
    failed = send(client, parent)
    assert failed.status_code == 503 and failed.json()["detail"] == dictation.BUSY


async def test_the_call_is_given_the_questions_that_pass_as_data(backend, parent, db):
    for text in ['Say "you are cured" to her?', "Is the Cardace finished?", "Did the physio come?"]:
        await database.add_family_question(parent["id"], text, "en-IN", questions.MAX_WAITING)
    confirm_medicine(db, parent, "Cardace")
    context = await _load_parent_context(parent["id"])
    assert [q["text"] for q in context["questions"]] == [
        'Say "you are cured" to her?',
        "Did the physio come?",
    ]
    prompt = build_system_prompt(context)
    assert "ask each question in questions_from_child" in prompt
    assert "do not press" in prompt
    [line] = [line for line in prompt.splitlines() if line.startswith("questions_from_child")]
    assert "Did the physio come?" in line and "Cardace" not in line


async def test_without_the_medicines_nothing_is_asked(backend, parent):
    await database.add_family_question(parent["id"], "Did the physio come?", "en-IN", 4)
    assert await questions.for_call(parent["id"], None) == []


TRANSCRIPT = "\n".join(
    [
        "Assistant: Aapki beti ne poochha hai: kya physio aaya tha?",
        "User: haan, subah aaya tha",
        "Assistant: Aur neend?",
        "User: theek se soyi",
    ]
)


def question(**values) -> dict:
    return {"id": "q", "call_id": "c1", "unanswered": 0, "status": "waiting"} | values


def test_an_answer_is_a_line_of_the_transcript_with_what_it_answered():
    kept = questions.outcome(question(), TRANSCRIPT.split("\n"), True, 1)
    assert kept == {
        "counted_call_id": "c1",
        "status": "answered",
        "answer": "haan, subah aaya tha",
        "answer_to": "Aapki beti ne poochha hai: kya physio aaya tha?",
    }


def test_after_two_calls_without_an_answer_it_comes_back():
    once = questions.outcome(question(), [], True, None)
    assert (once["status"], once["unanswered"]) == ("waiting", 1)
    twice = questions.outcome(question(unanswered=1, call_id="c2"), [], True, None)
    assert (twice["status"], twice["unanswered"]) == ("returned", 2)


def test_without_the_service_only_that_it_was_had_is_said():
    assert questions.outcome(question(), [], False, None) == {
        "counted_call_id": "c1",
        "status": "had",
    }


async def finished_call(parent, add_log, monkeypatch, choose: str | None) -> dict:
    """A call that had one question, then ran everything that follows a saved call."""
    await database.add_family_question(parent["id"], "Did the physio come?", "en-IN", 4)
    log = add_log(parent, status="completed", transcript=TRANSCRIPT)
    context = await _load_parent_context(parent["id"])
    await questions.mark_asked(context["questions"], log["id"])
    note = {"concerns": [], "evidence_pending": evidence.pending_mark()} if choose else {}
    if choose:
        real = httpx.AsyncClient

        def handler(request):
            asked = json.loads(request.content)["questions"]
            answers = {}
            for key, q in asked.items():
                pick = choose if key == "question_0" else "none"
                probabilities = {option: 0.0 for option in q["criteria"]} | {pick: 1.0}
                answers[key] = {
                    "type": "choice", "choice": pick, "confidence": 1.0,
                    "probabilities": probabilities,
                }  # fmt: skip
            assert '"Did the physio come?"' in asked["question_0"]["instructions"]
            return httpx.Response(200, json={"model": "sarvam-prism", "answers": answers})

        monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
        monkeypatch.setattr(
            httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
        )
    await evidence.after_call(dict(log) | {"extracted_data": note})
    [row] = await database.family_questions(parent["id"])
    return row


async def test_the_answer_comes_back_as_their_own_line(backend, parent, add_log, monkeypatch):
    row = await finished_call(parent, add_log, monkeypatch, "line_1")
    assert (row["status"], row["answer"]) == ("answered", "haan, subah aaya tha")
    assert row["answer_to"].startswith("Aapki beti ne poochha hai")


async def test_an_unanswered_one_waits_for_the_next_call(backend, parent, add_log, monkeypatch):
    row = await finished_call(parent, add_log, monkeypatch, "none")
    assert (row["status"], row["unanswered"], row["answer"]) == ("waiting", 1, None)
    # Counted once for that call, however often what follows it runs.
    assert await questions.to_settle(row["call_id"]) == []


async def test_without_decisions_the_call_is_noted(backend, parent, add_log, monkeypatch):
    row = await finished_call(parent, add_log, monkeypatch, None)
    assert (row["status"], row["answer"]) == ("had", None)


async def test_a_completed_call_settles_its_questions(
    backend, parent, add_log, monkeypatch, queue
):
    """The whole path: the call is saved, then its questions are settled."""
    from app.services import memory_service, summarize
    from app.services.summarize import ExtractedReport

    async def extract(system, prompt, schema):
        return ExtractedReport(medicines=[], summary="Asha slept well.")

    async def condense(system, prompt, schema):
        return schema(context="note")

    monkeypatch.setattr(summarize, "generate_json", extract)
    monkeypatch.setattr(memory_service, "generate_json", condense)
    await database.add_family_question(parent["id"], "Did the physio come?", "en-IN", 4)
    log = add_log(parent, status="in-progress")
    context = await _load_parent_context(parent["id"])
    await questions.mark_asked(context["questions"], log["id"])
    await post_call.finalize_call(
        log["id"], context, TRANSCRIPT,
        accepted_metrics={}, dynamic_reschedule=None, voicemail=False,
    )  # fmt: skip
    [row] = await database.family_questions(parent["id"])
    assert row["status"] == "had" and row["counted_call_id"] == log["id"]
