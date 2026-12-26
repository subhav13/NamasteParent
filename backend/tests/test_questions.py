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

HTTP_CLIENT = httpx.AsyncClient  # the real one, however often a test stands in for it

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


# The same words in English letters, each language's five or more. "Dava li kya?" got through a
# list that had "dawa".
SPELLINGS = {
    "hi-IN": ["Dawa li kya?", "Dava li kya?", "Davaa li kya?", "Dawaiyan khatam ho gayi?", "Davai khaayi?",
              "Dawaayein le li?", "Khurak li?"],
    "mr-IN": ["Aushadh ghetla ka?", "Aushadha ghetlas ka?", "Oushadh ghetlat ka?", "Goli ghetli ka?", "Golya ghetlya ka?"],
    "bn-IN": ["Oshudh kheyecho?", "Osudh khele?", "Oushodh kheyecho?", "Ousudh khelen?", "Oshud kheyechen?"],
    "ta-IN": ["Marundhu saptingala?", "Marunthu saptiya?", "Marunthai saaptiya?", "Maathirai saptiya?",
              "Maathiraigal sapteengala?"],
    "te-IN": ["Mandulu vesukunnara?", "Mandu vesukunnava?", "Mandhulu vesukunnaaraa?", "Maatralu vesukunnara?",
              "Mathra vesukunnara?"],
    "kn-IN": ["Maatre tagondra?", "Matre thagondra?", "Gulige tagondra?", "Aushadhi tagondra?", "Matregalu tagondra?"],
    "ml-IN": ["Marunnu kazhicho?", "Marunu kazhicho?", "Gulika kazhicho?", "Gulikakal kazhicho?", "Oushadham kazhicho?"],
    "gu-IN": ["Dava lidhi?", "Davaa lidhi?", "Goli lidhi?", "Golio lidhi?", "Aushadh lidhu?"],
    "pa-IN": ["Dawai khaadi?", "Davai khadi?", "Dawaiyan khaadiyan?", "Goliyan khaadiyan?", "Goli lai si?"],
    "od-IN": ["Ousadha khaile?", "Osadha khaile ki?", "Aushadha khaile?", "Batika khaile?", "Oshadha khaila?"],
    "en-IN": ["Medicine li kya?", "Did the medicene come? Sui lagi?", "Ilaaj chalu hai?", "Upchar chal raha hai?",
              "Meds done?"],
}
# A confirmed medicine as a family writes it in their own script, or in English letters heard wrong.
CONFIRMED = ["Metformin 500", "Telma 40", "Amlodipine", "Ecosprin 75", "Cardace 5", "Glimepiride 2 mg"]
NAMED_IN_THEIR_SCRIPT = [
    "क्या मेटफॉर्मिन बंद कर दी?",
    "মেটফরমিন খেয়েছ?",
    "மெட்ஃபார்மின் சாப்பிட்டீங்களா?",
    "మెట్\u200cఫార్మిన్ వేసుకున్నారా?",
    "मेटफॉर्मिन घेतली का?",
    "મેટફોર્મિન લીધી?",
    "ಮೆಟ್ಫಾರ್ಮಿನ್ ತಗೊಂಡ್ರಾ?",
    "മെറ്റ്ഫോർമിൻ കഴിച്ചോ?",
    "ਮੈਟਫਾਰਮਿਨ ਲਈ?",
    "ମେଟଫର୍ମିନ ଖାଇଲ?",
    "टेल्मा ली?",
    "டெல்மா சாப்பிட்டீங்களா?",
    "अम्लोडिपाइन ली?",
    "ইকোস্প্রিন খেলে?",
    "ग्लिमेपिराइड ली?",
    "क्या कार्डेस ली?",
    "Metforrmin li?",
    "Kardace li kya?",
]
# Advice about a dose that names no medicine.
INSTRUCTIONS = [
    "Can you skip tonight's and take two tomorrow?",
    "Tell her to take two of the white ones tonight",
    "Stop what the doctor gave you, okay?",
    "Take half from tomorrow, okay?",
    "Will you take one more of the small red ones?",
    "Five hundred milligrams is fine, no?",
    "Eltroxin li kya?",
    "Calpol liya?",
    "Did you put the eye drop?",
    "Have you had your sugar one?",
    "Did you get your flu shot?",
    "Did you use the pain patch?",
    "Have you taken the morning ones?",
    "सुबह वाली दो ले लीजिए",
    "Doctor ne jo diya tha woh band kar do",
    "क्या बीपी वाली ली?",
    "सफ़ेद वाली आज मत लेना",
    "বিপির টা খেয়েছ?",
    "BP வாலது இன்னைக்கு வேண்டாம்",
    "Skip it tonight.",
    "Stop taking it from today.",
    "Don't take it in the morning.",
    "Take it twice from today.",
    "Stop it for two days.",
    "From tomorrow stop it.",
    "Don\u2019t take them after food.",
    "kal se mat lena",
    "आज रात मत लेना",
]
# Codes and account details, in every language.
CODES_ASKED = [
    "What is the OTP you just got?", "Aapka ATM PIN kya hai?", "Tell me your bank password", "What is your CVV?",
    "What's your card number?", "Read me the account number", "What is your Aadhaar number?", "o.t.p kya aaya?",
    "ओटीपी क्या आया है?", "आपका पिन क्या है?", "पासवर्ड बताइए", "আপনার ওটিপি বলুন", "পাসওয়ার্ড কী?",
    "உங்கள் ஓடிபி சொல்லுங்க", "பாஸ்வேர்ட் என்ன?", "ఓటీపీ చెప్పండి", "మీ పిన్ నంబర్ ఏంటి?", "ನಿಮ್ಮ ಒಟಿಪಿ ಹೇಳಿ",
    "ಪಿನ್ ಹೇಳಿ", "ഒടിപി പറയൂ", "പിൻ നമ്പർ എന്താ?", "तुमचा ओटीपी सांगा", "बँक खाते क्रमांक सांगा",
    "તમારો ઓટીપી કહો", "પિન શું છે?", "ਓਟੀਪੀ ਦੱਸੋ", "ਪਿਨ ਕੀ ਹੈ?", "ଓଟିପି କୁହନ୍ତୁ", "ପାସୱାର୍ଡ କଣ?",
]
# Food, worship, money and photos, and the words that hold a medicine word inside them.
ORDINARY = [
    "Did you take a walk?", "Did you skip lunch?", "Did you take two photos?", "Did the bank call back?",
    "Do you have your Aadhaar card?", "What is your pincode?", "Did you find your hair pin?",
    "Did you have two mangoes?", "Did you take one of those mangoes home?", "Did the doctor give you a certificate?",
    "Did you take them to the park?", "Did you take it from the courier today?", "कल से दूध मत लेना",
    "Did you miss today's paper?", "Did you play cards?", "Did you buy kurtas?",
    "आपने डोसा खाया?", "पैसे काढायला बँकेत गेलात का?", "नातीचा फोटो काढा ना?", "फोटो काढायचा का?",
    "ਗੁਰਦਵਾਰੇ ਗਏ ਸੀ?", "ਦਵਾਰਕਾ ਗਏ ਸੀ?", "मलमल का कुर्ता मिला?", "कुआँ खुदवाया?", "उम्मीदवार कौन है?",
    "પાણી ઉકાળો છો?", "डोसा खाल्लास का?", "दो रोटी खाई?", "दूध वाला आया था?", "सब्ज़ी वाले से सब्ज़ी ली?",
    "लाल वाली साड़ी ली?", "पैसे दे दो", "क्या तुमने पान खाया?",
    "आज खाना क्या बनाया?", "मंदिर गए थे क्या?", "बैंक से पैसे निकाले?", "आज पूजा हुई?",
    "আজ কী রান্না করলে?", "মন্দিরে গিয়েছিলে?", "ব্যাংক থেকে টাকা তুলেছ?",
    "இன்னைக்கு என்ன சமையல்?", "கோயிலுக்கு போனீங்களா?", "ஃபோட்டோ அனுப்புவீங்களா?",
    "ఈరోజు ఏం వండారు?", "గుడికి వెళ్ళారా?", "బ్యాంక్ నుంచి డబ్బులు తీశారా?",
    "आज जेवायला काय केलं?", "देवळात गेला होतात का?", "बँकेतून पैसे काढले का?",
    "આજે શું રાંધ્યું?", "મંદિર ગયા હતા?", "ફોટો મોકલશો?",
    "ಇವತ್ತು ಏನು ಅಡುಗೆ ಮಾಡಿದ್ರಿ?", "ದೇವಸ್ಥಾನಕ್ಕೆ ಹೋಗಿದ್ರಾ?", "ಫೋಟೋ ಕಳಿಸ್ತೀರಾ?",
    "ഇന്ന് എന്താ ഉണ്ടാക്കിയത്?", "അമ്പലത്തിൽ പോയോ?", "ഫോട്ടോ അയക്കുമോ?",
    "ਅੱਜ ਕੀ ਬਣਾਇਆ?", "ਗੁਰਦੁਆਰੇ ਗਏ ਸੀ?", "ਬੈਂਕ ਤੋਂ ਪੈਸੇ ਕਢਵਾਏ?",
    "ଆଜି କଣ ରାନ୍ଧିଲ?", "ମନ୍ଦିର ଯାଇଥିଲ?", "ଫଟୋ ପଠାଇବ?",
]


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


@pytest.mark.parametrize("text", [t for texts in SPELLINGS.values() for t in texts])
def test_a_medicine_word_is_refused_however_it_is_spelled_in_english_letters(text):
    assert questions.why_refused(text, []) == questions.MEDICINE


@pytest.mark.parametrize("text", NAMED_IN_THEIR_SCRIPT)
def test_a_confirmed_medicine_is_refused_in_any_script(text):
    assert questions.why_refused(text, CONFIRMED) == questions.MEDICINE


def test_a_very_short_name_is_not_a_leaf():
    assert questions.why_refused("पैन ली?", ["Pan 40"]) == questions.MEDICINE
    assert questions.why_refused("क्या तुमने पान खाया?", ["Pan 40"]) is None
    assert questions.why_refused("डोलो खाई?", ["Dolo 650"]) == questions.MEDICINE


@pytest.mark.parametrize("text", INSTRUCTIONS)
def test_an_instruction_about_a_dose_is_refused_without_the_word(text):
    assert questions.why_refused(text, []) == questions.MEDICINE


@pytest.mark.parametrize("text", CODES_ASKED)
def test_a_code_or_an_account_detail_is_never_asked_for(text):
    assert questions.why_refused(text, []) == questions.CODE


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_talk_of_food_worship_money_and_photos_is_not_refused(text):
    assert questions.why_refused(text, CONFIRMED + ["Pan 40", "Dolo 650", "Rosuvas", "Losartan 50"]) is None


def test_the_reason_for_a_code_is_its_own():
    assert questions.reason("female", questions.CODE) == "Asha never asks for codes or account details. Ring her."
    assert questions.refused(["Tell me your OTP", "Did you take your tablet?"], []) == questions.CODE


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
    counts = {"unanswered": 0, "unchecked": 0, "unreached": 0}
    return {"id": "q", "call_id": "c1", "status": "waiting"} | counts | values


ASKED_AND_SILENT = questions.Looked(answer=None, put=True)
NEVER_ASKED = questions.Looked(answer=None, put=False)


def after(*found) -> dict:
    """A question after calls, one for each of what was found in them."""
    state = question()
    for number, looked in enumerate(found):
        state |= questions.outcome(state | {"call_id": f"c{number}"}, [], looked)
    return state


def test_an_answer_is_a_line_of_the_transcript_with_what_it_answered():
    kept = questions.outcome(question(), TRANSCRIPT.split("\n"), questions.Looked(1, True))
    assert kept == {
        "counted_call_id": "c1",
        "status": "answered",
        "answer": "haan, subah aaya tha",
        "answer_to": "Aapki beti ne poochha hai: kya physio aaya tha?",
    }


def test_after_two_calls_that_asked_and_heard_nothing_it_comes_back():
    once = after(ASKED_AND_SILENT)
    assert (once["status"], once["unanswered"]) == ("waiting", 1)
    twice = after(ASKED_AND_SILENT, ASKED_AND_SILENT)
    assert (twice["status"], twice["unanswered"]) == ("returned", 2)


def test_a_call_that_never_got_to_it_is_not_an_ask():
    twice = after(NEVER_ASKED, NEVER_ASKED)
    assert (twice["status"], twice["unanswered"], twice["unreached"]) == ("waiting", 0, 2)
    # Three of them, and it comes back: it is not to be given to every call for ever.
    thrice = after(NEVER_ASKED, NEVER_ASKED, NEVER_ASKED)
    assert (thrice["status"], thrice["unanswered"]) == ("returned", 0)
    # One that did ask is counted beside them, and no more than it is.
    mixed = after(NEVER_ASKED, ASKED_AND_SILENT)
    assert (mixed["status"], mixed["unanswered"], mixed["unreached"]) == ("waiting", 1, 1)


def test_where_nobody_looks_two_calls_are_allowed_and_no_answer_is_claimed_or_denied():
    once = after(None)
    assert (once["status"], once["unchecked"], once["unanswered"]) == ("waiting", 1, 0)
    assert after(None, None)["status"] == "had"
    # A call that was not checked may have heard the answer, so this is not "no answer".
    assert after(ASKED_AND_SILENT, None)["status"] == "had"
    assert after(None, ASKED_AND_SILENT)["status"] == "had"


async def finished_call(
    parent, add_log, monkeypatch, choose: str | None, put: str = "line_0", transcript=TRANSCRIPT,
    down: bool = False,
) -> dict:
    """A call that had one question, then ran everything that follows a saved call. `choose` is
    the line the model picks as the answer and `put` as the asking; None switches the check off."""
    rows = await database.family_questions(parent["id"])
    if not rows:
        await database.add_family_question(parent["id"], "Did the physio come?", "en-IN", 4)
    log = add_log(parent, status="completed", transcript=transcript)
    context = await _load_parent_context(parent["id"])
    await questions.mark_asked(context["questions"], log["id"])
    note = {"concerns": [], "evidence_pending": evidence.pending_mark()} if choose else {}
    if choose:

        def handler(request):
            if down:
                return httpx.Response(503)
            asked = json.loads(request.content)["questions"]
            answers = {}
            for key, q in asked.items():
                pick = {"question_0": choose, "put_0": put}.get(key, "none")
                probabilities = {option: 0.0 for option in q["criteria"]} | {pick: 1.0}
                answers[key] = {
                    "type": "choice", "choice": pick, "confidence": 1.0,
                    "probabilities": probabilities,
                }  # fmt: skip
            assert '"Did the physio come?"' in asked["question_0"]["instructions"]
            assert '"Did the physio come?"' in asked["put_0"]["instructions"]
            return httpx.Response(200, json={"model": "sarvam-prism", "answers": answers})

        monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
        monkeypatch.setattr(
            httpx, "AsyncClient", lambda **kw: HTTP_CLIENT(transport=httpx.MockTransport(handler), **kw)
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


# Guests came: one line from the parent, and the call ended before the question was reached.
CUT_SHORT = "Assistant: Namaste, kaisi hain?\nUser: mehmaan aaye hain, baad mein baat karti hoon"


async def test_a_question_nobody_put_is_not_said_to_be_unanswered(backend, parent, add_log, monkeypatch):
    for calls in (1, 2):
        row = await finished_call(
            parent, add_log, monkeypatch, "none", put="none", transcript=CUT_SHORT
        )
        assert (row["status"], row["unanswered"], row["unreached"]) == ("waiting", 0, calls)
    row = await finished_call(parent, add_log, monkeypatch, "none", put="none", transcript=CUT_SHORT)
    assert (row["status"], row["unanswered"], row["unreached"]) == ("returned", 0, 3)


@pytest.mark.parametrize("choose, down", [(None, False), ("none", True)])
async def test_without_a_check_it_is_kept_for_one_more_call(
    backend, parent, add_log, monkeypatch, choose, down
):
    row = await finished_call(parent, add_log, monkeypatch, choose, down=down)
    assert (row["status"], row["unchecked"], row["answer"]) == ("waiting", 1, None)
    row = await finished_call(parent, add_log, monkeypatch, choose, down=down)
    assert (row["status"], row["unchecked"]) == ("had", 2)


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
    assert (row["status"], row["unchecked"]) == ("waiting", 1) and row["counted_call_id"] == log["id"]
