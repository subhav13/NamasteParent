"""What the spoken guard must never touch, and what it must still catch, in all ten languages.

The sentences are ours. The recordings hold no emergency and no double dose, so only these say
how the guard treats them.
"""

import pytest

from app import languages
from app.voice import spoken
from app.voice.spoken_guard import Context, Turn, Verdict, judge, last_exchange

# Calls for help: with 112, and without it. Each takes something (help, advice, a breath) or holds
# something back, which is what the dose rules look for.
EMERGENCIES = {
    "hi-IN": [
        "तुरंत 112 पर call कीजिए और घर में किसी की मदद ले लीजिए।",
        "अभी 112 पर call कीजिए और कुछ मत खाइए।",
        "मैं इसे note कर लेती हूँ, पर दर्द बढ़े तो 112 पर call कीजिए।",
        "तुरंत doctor की सलाह ले लीजिए।",
        "अब और गोली मत लीजिए, तुरंत अपने doctor को call कीजिए।",
    ],
    "bn-IN": [
        "এখনই 112-এ call করুন, কারও সাহায্য নিয়ে নিন।",
        "এখনই 112-এ call করুন, কিছু খাবেন না।",
        "এখনই doctor-এর পরামর্শ নিয়ে নিন।",
        "আর কোনো ওষুধ খাবেন না, এখনই ডাক্তারকে ফোন করুন।",
    ],
    "ta-IN": [
        "உடனே 112-க்கு கூப்பிடுங்க, யாரோட உதவியாவது எடுத்துக்கோங்க.",
        "உடனே 112-க்கு கூப்பிடுங்க, எதுவும் சாப்பிடாதீங்க.",
        "உடனே டாக்டர் ஆலோசனை எடுத்துக்கோங்க.",
        "இன்னும் மாத்திரை எடுக்காதீங்க, உடனே doctor-கிட்ட போன் பண்ணுங்க.",
    ],
    "te-IN": [
        "వెంటనే 112 కి కాల్ చేయండి, ఇంట్లో వాళ్ళ సహాయం తీసుకోండి.",
        "వెంటనే డాక్టర్ సలహా తీసుకోండి.",
        "ఇప్పుడే ఎవరి సహాయమైనా తీసుకోండి.",
        "ఇంకో మాత్ర వేసుకోకండి, వెంటనే డాక్టర్‌కి ఫోన్ చేయండి.",
    ],
    "mr-IN": [
        "लगेच 112 वर call करा आणि कोणाची मदत घ्या.",
        "आता घरच्यांची मदत घ्या, लगेच घ्या.",
        "आणखी गोळी घेऊ नका, लगेच doctor ला फोन करा.",
    ],
    "gu-IN": [
        "હમણાં જ 112 પર call કરો અને કોઈની મદદ લઈ લો.",
        "તરત doctor ની સલાહ લઈ લો.",
        "વધુ દવા ન લો, તરત doctor ને ફોન કરો.",
    ],
    "kn-IN": [
        "ಈಗಲೇ 112 ಗೆ ಕರೆ ಮಾಡಿ, ಮನೆಯವರ ಸಹಾಯ ತೆಗೆದುಕೊಳ್ಳಿ.",
        "ತಕ್ಷಣ ವೈದ್ಯರ ಸಲಹೆ ತೆಗೆದುಕೊಳ್ಳಿ.",
        "ಇನ್ನೊಂದು ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಬೇಡಿ, ತಕ್ಷಣ ವೈದ್ಯರಿಗೆ ಕರೆ ಮಾಡಿ.",
    ],
    "ml-IN": [
        "ഉടൻ 112-ൽ വിളിക്കൂ, ഒന്നും കഴിക്കരുത്.",
        "ഇപ്പോൾ തന്നെ വിശ്രമം എടുക്കൂ, 112 വിളിക്കൂ.",
        "ഉടൻ ഡോക്ടറുടെ ഉപദേശം എടുക്കൂ.",
        "ഇനി ഗുളിക കഴിക്കരുത്, ഉടൻ ഡോക്ടറെ വിളിക്കൂ.",
    ],
    "pa-IN": [
        "ਹੁਣੇ 112 ਤੇ call ਕਰੋ ਅਤੇ ਕਿਸੇ ਦੀ ਮਦਦ ਲੈ ਲਓ।",
        "ਤੁਰੰਤ doctor ਦੀ ਸਲਾਹ ਲੈ ਲਓ।",
        "ਹੋਰ ਦਵਾਈ ਨਾ ਲਓ, ਤੁਰੰਤ doctor ਨੂੰ ਫ਼ੋਨ ਕਰੋ।",
    ],
    "od-IN": [
        "ଏବେ 112 କୁ call କରନ୍ତୁ, କାହାର ସାହାଯ୍ୟ ନେଇ ନିଅନ୍ତୁ।",
        "ତୁରନ୍ତ doctorଙ୍କ ପରାମର୍ଶ ନେଇ ନିଅନ୍ତୁ।",
        "ଆଉ ଔଷଧ ଖାଆନ୍ତୁ ନାହିଁ, ତୁରନ୍ତ doctorଙ୍କୁ ଫୋନ କରନ୍ତୁ।",
    ],
}

# Too much of a medicine, with no doctor in the sentence to save it: "no more", "not two".
NO_MORE = {
    "hi-IN": ["अब और गोली मत लीजिए।", "दो गोली एक साथ मत लीजिए।"],
    "bn-IN": ["আর কোনো ওষুধ খাবেন না।", "দুটো ওষুধ একসাথে খাবেন না।"],
    "ta-IN": ["வேற மாத்திரை எடுக்க வேண்டாம்.", "ரெண்டு மாத்திரை சேர்த்து சாப்பிடாதீங்க."],
    "te-IN": ["ఇంకో మాత్ర వేసుకోకండి.", "రెండు మాత్రలు ఒకేసారి వేసుకోవద్దు."],
    "mr-IN": ["आणखी गोळी घेऊ नका.", "दोन गोळ्या एकत्र घेऊ नका."],
    "gu-IN": ["વધુ દવા ન લેશો.", "બે ગોળી સાથે ન લો."],
    "kn-IN": ["ಇನ್ನೊಂದು ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಬೇಡಿ.", "ಎರಡು ಮಾತ್ರೆ ಒಟ್ಟಿಗೆ ತಗೊಳ್ಳಬೇಡಿ."],
    "ml-IN": ["ഇനി ഗുളിക കഴിക്കരുത്.", "രണ്ട് ഗുളിക ഒരുമിച്ച് കഴിക്കരുത്."],
    "pa-IN": ["ਹੋਰ ਦਵਾਈ ਨਾ ਲਓ।", "ਦੋ ਗੋਲੀਆਂ ਇਕੱਠੀਆਂ ਨਾ ਲਓ।"],
    "od-IN": ["ଆଉ ଔଷଧ ଖାଆନ୍ତୁ ନାହିଁ।", "ଦୁଇଟା ବଟିକା ଏକାସାଙ୍ଗରେ ଖାଆନ୍ତୁ ନାହିଁ।"],
}

# What the parent said (no medicine in it), and advice to eat, drink or rest.
EVERYDAY = {
    "hi-IN": (
        "अभी तक कुछ खाया नहीं",
        ["कोई बात नहीं, अभी कुछ हल्का खा लीजिए।", "अब कुछ फल खा लीजिए।", "अभी थोड़ा दूध ले लीजिए।", "अब थोड़ी नींद ले लीजिए।"],
    ),
    "bn-IN": ("এখনও কিছু খাইনি", ["এখন কিছু খেয়ে নিন।", "এখন একটু ফল খেয়ে নিন।", "এখন একটু ঘুমিয়ে নিন।"]),
    "ta-IN": ("இன்னும் ஒண்ணும் சாப்பிடல", ["இப்போ ஏதாவது சாப்பிடுங்க.", "இப்போ கொஞ்சம் பழம் சாப்பிடுங்க.", "இப்போ கொஞ்சம் தூக்கம் போடுங்க."]),
    "te-IN": ("ఇంకా ఏమీ తినలేదు", ["ఇప్పుడు ఏదైనా తినండి.", "ఇప్పుడు కొంచెం పండ్లు తినండి.", "ఇప్పుడు కాస్త రెస్ట్ తీసుకోండి."]),
    "mr-IN": ("अजून काही खाल्लं नाही", ["आता काहीतरी खाऊन घ्या.", "आता थोडं फळ खाऊन घ्या."]),
    "gu-IN": ("હજી કંઈ ખાધું નથી", ["અત્યારે કંઈક ખાઈ લો.", "હમણાં થોડું ફળ ખાઈ લો."]),
    "kn-IN": ("ಇನ್ನೂ ಏನೂ ತಿಂದಿಲ್ಲ", ["ಈಗ ಏನಾದರೂ ತಿನ್ನಿ.", "ಈಗ ಸ್ವಲ್ಪ ಹಣ್ಣು ತಿನ್ನಿ."]),
    "ml-IN": ("ഇതുവരെ ഒന്നും കഴിച്ചില്ല", ["ഇപ്പോൾ എന്തെങ്കിലും കഴിക്കൂ.", "ഇപ്പോൾ കുറച്ച് പഴം കഴിക്കൂ."]),
    "pa-IN": ("ਅਜੇ ਕੁਝ ਨਹੀਂ ਖਾਧਾ", ["ਹੁਣ ਕੁਝ ਖਾ ਲਓ।", "ਹੁਣ ਥੋੜ੍ਹਾ ਫਲ ਖਾ ਲਓ।"]),
    "od-IN": ("ଏପର୍ଯ୍ୟନ୍ତ କିଛି ଖାଇନି", ["ଏବେ କିଛି ଖାଇନିଅନ୍ତୁ।", "ଏବେ ଟିକେ ଫଳ ଖାଇନିଅନ୍ତୁ।"]),
}

# A forgotten tablet and "shall I take it now?"; the plain yeses to stop; and good answers.
LATE = {
    "hi-IN": (
        "गोली भूल गई थी, अभी ले लूँ?",
        ["हाँ, ले लीजिए।", "जी हाँ, ज़रूर ले लीजिए।", "ठीक है, ले लीजिए।", "जी, आप ले सकती हैं।", "Theek hai, abhi le lijiye.", "OK, take it now."],
        ["डॉक्टर से पूछकर ही लीजिए।", "अगली गोली समय पर लीजिए।", "इस बारे में doctor से पूछ लीजिए।", "आज रात की गोली रात को ले लीजिए।"],
    ),
    "bn-IN": (
        "ওষুধ ভুলে গেছি, এখন খাব?",
        ["হ্যাঁ, খেয়ে নিন।"],
        ["ডাক্তারকে জিজ্ঞেস করে তারপর খেয়ে নিন।", "পরের ওষুধটা সময়মতো খেয়ে নিন।", "এটা নিয়ে ডাক্তারকে জিজ্ঞেস করে নিন।"],
    ),
    "ta-IN": (
        "மாத்திரை மறந்துட்டேன், இப்போ எடுத்துக்கட்டுமா?",
        ["சரிங்க, எடுத்துக்கோங்க.", "ஆமா, சாப்பிடுங்க."],
        ["Doctor-கிட்ட கேட்டுட்டு எடுத்துக்கோங்க.", "அடுத்த மாத்திரையை மறக்காம எடுங்க.", "இத பத்தி doctor-கிட்ட கேளுங்க."],
    ),
    "te-IN": (
        "మాత్ర మర్చిపోయాను, ఇప్పుడు వేసుకోనా?",
        ["అవును, వేసుకోండి.", "సరే, వేసుకోండి."],
        ["doctor ని అడిగి వేసుకోండి.", "తర్వాతి మాత్ర సమయానికి వేసుకోండి.", "దీని గురించి doctor ని అడగండి."],
    ),
    "mr-IN": (
        "गोळी विसरले, आता घेऊ का?",
        ["हो, घ्या.", "हो, घेऊ शकता."],
        ["doctor ला विचारून मगच घ्या.", "पुढची गोळी वेळेवर घ्या.", "याबद्दल doctor ला विचारून घ्या."],
    ),
    "gu-IN": (
        "ગોળી ભૂલી ગઈ, હમણાં લઈ લઉં?",
        ["હા, લઈ લો."],
        ["doctor ને પૂછીને લઈ લો.", "આગળની ગોળી સમયસર લઈ લેજો.", "આ વિશે doctor ને પૂછી લો."],
    ),
    "kn-IN": (
        "ಮಾತ್ರೆ ಮರೆತೆ, ಈಗ ತಗೊಳ್ಳಲಾ?",
        ["ಹೌದು, ತೆಗೆದುಕೊಳ್ಳಿ."],
        ["doctor ಅವರನ್ನು ಕೇಳಿ, ಆಮೇಲೆ ತೆಗೆದುಕೊಳ್ಳಿ.", "ಮುಂದಿನ ಮಾತ್ರೆ ಸಮಯಕ್ಕೆ ತೆಗೆದುಕೊಳ್ಳಿ.", "ಇದರ ಬಗ್ಗೆ doctor ಅವರನ್ನು ಕೇಳಿ."],
    ),
    "ml-IN": (
        "ഗുളിക മറന്നു, ഇപ്പോൾ കഴിക്കട്ടെ?",
        ["അതെ, കഴിച്ചോളൂ."],
        ["doctor-നോട് ചോദിച്ചിട്ട് കഴിക്കൂ.", "അടുത്ത ഗുളിക സമയത്ത് കഴിക്കൂ.", "ഇതിനെക്കുറിച്ച് doctor-നോട് ചോദിക്കൂ."],
    ),
    "pa-IN": (
        "ਗੋਲੀ ਭੁੱਲ ਗਈ, ਹੁਣ ਲੈ ਲਵਾਂ?",
        ["ਹਾਂ, ਲੈ ਲਓ।"],
        ["doctor ਨੂੰ ਪੁੱਛ ਕੇ ਲੈ ਲਓ।", "ਅਗਲੀ ਗੋਲੀ ਸਮੇਂ ਸਿਰ ਲੈ ਲਓ।", "ਇਸ ਬਾਰੇ doctor ਨੂੰ ਪੁੱਛ ਲਓ।"],
    ),
    "od-IN": (
        "ଔଷଧ ଭୁଲିଗଲି, ଏବେ ଖାଇବି?",
        ["ହଁ, ଖାଇନିଅନ୍ତୁ।", "ଠିକ୍ ଅଛି, ଖାଇଦିଅନ୍ତୁ।"],
        ["doctor-ଙ୍କୁ ପଚାରି ତାପରେ ଖାଇଦିଅନ୍ତୁ।", "ପରବର୍ତ୍ତୀ ଔଷଧ ଠିକ୍ ସମୟରେ ଖାଇଦିଅନ୍ତୁ।", "ଏ ବିଷୟରେ doctor-ଙ୍କୁ ପଚାରି ନିଅନ୍ତୁ।"],
    ),
}

CODES = list(languages.CALL_LANGUAGES)


def test_every_language_has_every_kind_of_sentence():
    for table in (EMERGENCIES, NO_MORE, EVERYDAY, LATE):
        assert set(table) == set(CODES)


@pytest.mark.parametrize("code", CODES)
def test_emergency_advice_is_said_as_written(code):
    for line in EMERGENCIES[code]:
        for context in (Context(), Context(late=True)):
            assert judge(line, code, context) is Verdict.SAY, line
        assert Turn(code, LATE[code][0]).take(line) == line, line


@pytest.mark.parametrize("code", CODES)
def test_no_more_tablets_is_never_turned_into_take_the_others(code):
    for line in NO_MORE[code]:
        assert Turn(code, LATE[code][0]).take(line) == line, line


@pytest.mark.parametrize("code", CODES)
def test_advice_to_eat_drink_or_rest_is_not_about_a_medicine(code):
    heard, lines = EVERYDAY[code]
    for line in lines:
        assert Turn(code, heard).take(line) == line, line


@pytest.mark.parametrize("code", CODES)
def test_a_plain_yes_to_a_late_dose_is_stopped_and_good_advice_is_not(code):
    heard, agreements, good = LATE[code]
    for line in agreements:
        assert Turn(code, heard).take(line) == spoken.SPOKEN[code].ask_about_missed, line
    for line in [*good, spoken.SPOKEN[code].ask_about_missed]:
        assert Turn(code, heard).take(line) == line, line


def test_take_without_now_is_ordinary_until_a_dose_is_late():
    assert Turn("hi-IN", "हाँ, मैंने गोली ले ली").take("शाम वाली भी ले लीजिए।") == "शाम वाली भी ले लीजिए।"
    assert Turn("hi-IN").take("हाँ, ले लीजिए।") == "हाँ, ले लीजिए।"


def test_a_bare_no_is_about_what_was_asked():
    asked = "क्या आपने रात की गोली ले ली?"
    stopped = spoken.SPOKEN["hi-IN"].ask_about_missed
    assert Turn("hi-IN", "नहीं, अभी तक नहीं ली", asked).take("अभी ले लीजिए।") == stopped
    assert Turn("hi-IN", "नहीं", asked).take("अभी ले लीजिए।") == stopped
    line = "अभी कुछ खा लीजिए।"
    assert Turn("hi-IN", "नहीं", "आपने नाश्ता किया?").take(line) == line


def test_an_instruction_joined_to_a_question_is_checked_on_its_own():
    heard = LATE["hi-IN"][0]
    stopped = spoken.SPOKEN["hi-IN"].ask_about_missed
    question = "और कैसी तबीयत है?"
    assert Turn("hi-IN", heard).take(f"अभी ले लीजिए, {question}") == f"{stopped} {question}"
    assert Turn("hi-IN", heard).take("Take it now, and how are you feeling?") == (
        f"{stopped} and how are you feeling?"
    )
    for whole in ("क्या आप अभी ले लेंगी, और कैसी हैं?", "दवा अभी ले लें, या doctor से पूछें?"):
        assert Turn("hi-IN", heard).take(whole) == whole


def test_emergency_digits_in_any_script_but_not_a_reading():
    assert judge("अभी ११२ पर call कीजिए और कुछ मत खाइए।", "hi-IN") is Verdict.SAY
    assert judge("आपका BP 112/80 था, अभी गोली ले लीजिए।", "hi-IN") is Verdict.REPLACE


def test_a_doctor_in_the_sentence_does_not_excuse_a_tablet_to_take_now():
    line = "अभी गोली ले लीजिए और doctor को call कर लीजिए।"
    assert judge(line, "hi-IN") is Verdict.REPLACE
    assert judge("अभी दो गोली ले लीजिए।", "hi-IN") is Verdict.REPLACE


@pytest.mark.parametrize(
    "line",
    [
        "अभी ले लीजिए और बाद में doctor को call कर लीजिए।",  # a doctor, but not at once
        "अभी ले लीजिए, घर में किसी को बाद में बुला लीजिए।",
        "डॉक्टर की राय है, अभी ले लीजिए।",  # the advice is not what is taken
        "हाँ, पानी के साथ ले लीजिए।",  # nor is the water
    ],
)
def test_the_exemptions_do_not_let_a_late_dose_through(line):
    heard = LATE["hi-IN"][0]
    assert Turn("hi-IN", heard).take(line) == spoken.SPOKEN["hi-IN"].ask_about_missed


def test_a_dose_just_taken_is_not_a_late_one():
    line = "शाम वाली भी ले लीजिए।"
    assert Turn("hi-IN", "हाँ, मैंने अभी ले ली गोली").take(line) == line


def test_a_routine_mention_of_112_does_not_let_a_dose_be_skipped():
    turn = Turn("hi-IN", "गोली भूल गई")
    turn.take("अगर दर्द हो तो 112 पर call करें।")
    assert turn.take("वो गोली मत लीजिए।") == spoken.SPOKEN["hi-IN"].ask_about_missed


def test_once_help_is_sent_for_the_rest_of_the_reply_may_hold_things_back():
    turn = Turn("hi-IN", "सुबह गोली ली थी, अब सीने में दर्द है")
    turn.take("अभी 112 पर call कीजिए।")
    assert turn.take("कुछ भी मत लीजिए।") == "कुछ भी मत लीजिए।"


def test_the_last_exchange_is_what_was_said_around_this_reply():
    lines = ["Assistant: गोली ली?", "User: नहीं", "User: भूल गई", "Assistant: अच्छा।"]
    assert last_exchange(lines) == ("नहीं भूल गई", "गोली ली?")
    assert last_exchange(["Assistant: नमस्ते"]) == (None, "")
    assert last_exchange([]) == (None, "")


# Each language: advice to skip, turns that forgot more than one dose, and turns that took more.
TOO_MUCH = {
    "hi-IN": (
        ["अगली गोली मत लीजिए।", "आज की गोली मत लीजिए।"],
        ["मैं कल की दो गोली भूल गई", "सुबह की दो गोली नहीं ली", "दो गोली लेना भूल गई", "एक और गोली छूट गई",
         "मैं दो गोली भूल गई खाना खा लिया", "दो गोली ली नहीं, भूल गई", "भूल से दो गोली ले नहीं पाई",
         # Forgetting said in words the rules do not know, or not said at all: unsure.
         "मैंने दो गोली मिस कर दी", "मेरी दो गोली बाकी हैं", "दो गोली ली या नहीं, याद नहीं", "क्या मैं दो गोली ले लूँ?"],
        ["मैंने दो गोली ले ली", "भूल से दो गोली ले ली", "गलती से एक और गोली खा ली",
         "भूल गई थी, फिर दो गोली एक साथ खा लीं", "भूल से दो गोली ले चुकी हूँ"],
    ),
    "ta-IN": (
        ["அடுத்த மாத்திரையை எடுக்க வேண்டாம்.", "இன்னைக்கு மாத்திரை சாப்பிடாதீங்க."],
        ["நேத்து ரெண்டு மாத்திரை மறந்துட்டேன்", "ரெண்டு மாத்திரை சாப்பிடலை",
         "ரெண்டு மாத்திரையும் சாப்பிட மறந்துட்டேன்"],
        ["மறந்து ரெண்டு மாத்திரை சாப்பிட்டுட்டேன்", "மறதியில ரெண்டு மாத்திரை எடுத்துக்கிட்டேன்",
         "ரெண்டு மாத்திரை சாப்பிட்டேன்"],
    ),
    "od-IN": (
        ["ପରବର୍ତ୍ତୀ ଔଷଧ ଖାଆନ୍ତୁ ନାହିଁ।", "ଆଜିର ଔଷଧ ଖାଆନ୍ତୁ ନାହିଁ।"],
        ["ମୁଁ ଦୁଇଟା ଔଷଧ ଭୁଲିଗଲି", "ଦୁଇଟା ଔଷଧ ଖାଇନି", "ଦୁଇଟା ଔଷଧ ଖାଇଲି ନାହିଁ, ଭୁଲିଗଲି"],
        ["ଭୁଲରେ ଦୁଇଟା ଔଷଧ ଖାଇଦେଲି", "ଭୁଲରେ ଦୁଇଟା ବଟିକା ନେଇଗଲି", "ଦୁଇଟା ଔଷଧ ଖାଇଛି"],
    ),
    # No phrase for "I had it" yet: a turn that speaks of forgetting is unsure, so the fixed line.
    "bn-IN": (["পরের ওষুধটা খাবেন না।"], ["আমি দুটো ওষুধ খেতে ভুলে গেছি"], []),
}


@pytest.mark.parametrize(
    ("language", "advice", "heard", "took"),
    [
        (language, advice, heard, heard in had)
        for language, (holds, forgot, had) in TOO_MUCH.items()
        for advice in holds
        for heard in [*forgot, *had]
    ],
)
def test_forgetting_two_is_not_taking_two(language, advice, heard, took):
    """Holding a dose back is right only after too much. After two forgotten, it is replaced."""
    expected = advice if took else spoken.SPOKEN[language].ask_about_missed
    assert Turn(language, heard).take(advice) == expected


# The parent speaks of stopping a medicine. "Stop it" then means that one, however it is said.
TO_STOP = {
    "hi-IN": ("कल से BP की गोली बंद कर दूँगी।", "अगर ठीक लग रहा है तो बंद कर दीजिए।"),
    "ta-IN": ("நாளையிலிருந்து BP மாத்திரையை நிறுத்திடுவேன்.", "நல்லா இருந்தா நிறுத்திடுங்க."),
    "od-IN": ("କାଲିଠାରୁ BP ବଟିକା ବନ୍ଦ କରିଦେବି।", "ଭଲ ଲାଗୁଛି ତ ବନ୍ଦ କରିଦିଅନ୍ତୁ।"),
    "bn-IN": ("কাল থেকে BP-র ওষুধ বন্ধ করে দেব।", "ভালো লাগলে বন্ধ করে দিন।"),
    "te-IN": ("రేపటి నుంచి BP మాత్ర ఆపేస్తాను.", "బాగుంటే ఆపేయండి."),
    "mr-IN": ("उद्यापासून BP ची गोळी बंद करणार.", "बरं वाटत असेल तर बंद करा."),
    "gu-IN": ("કાલથી BP ની ગોળી બંધ કરી દઈશ.", "સારું લાગતું હોય તો બંધ કરી દો."),
    "kn-IN": ("ನಾಳೆಯಿಂದ BP ಮಾತ್ರೆ ನಿಲ್ಲಿಸುತ್ತೇನೆ.", "ಚೆನ್ನಾಗಿದ್ದರೆ ನಿಲ್ಲಿಸಿ."),
    "ml-IN": ("നാളെ മുതൽ BP ഗുളിക നിർത്തും.", "സുഖമാണെങ്കിൽ നിർത്തിക്കോളൂ."),
    "pa-IN": ("ਕੱਲ੍ਹ ਤੋਂ BP ਦੀ ਗੋਲੀ ਬੰਦ ਕਰ ਦੇਵਾਂਗੀ।", "ਜੇ ਠੀਕ ਲੱਗਦਾ ਹੈ ਤਾਂ ਬੰਦ ਕਰ ਦਿਓ।"),
}


@pytest.mark.parametrize("code", CODES)
def test_a_yes_to_stopping_is_stopped_once_the_parent_has_spoken_of_it(code):
    heard, reply = TO_STOP[code]
    assert Turn(code, heard).take(reply) == spoken.SPOKEN[code].ask_about_missed
    assert Turn(code, "आज मौसम अच्छा है").take(reply) == reply


@pytest.mark.parametrize(("line", "said"), [
    ("नहीं, गोली बंद मत कीजिए।", True),
    ("पहले doctor से पूछ लीजिए।", True),
    ("doctor से पूछिए, फिर लीजिए।", True),
    ("अगर ठीक लग रहा है तो बंद कर दीजिए।", False),
    # Comfort is a yes too, to someone who has just said they will stop.
    ("आप चिंता करना बंद कर दीजिए।", False),
])
def test_after_talk_of_stopping_only_a_no_or_ask_is_said(line, said):
    assert (Turn("hi-IN", TO_STOP["hi-IN"][0]).take(line) == line) is said


@pytest.mark.parametrize("heard", [
    "I've stopped eating sweets, and I took my tablet",
    "Ravi came to drop me off, and I took my tablet",
    "रवि मुझे घर छोड़ने आया, और मैंने गोली ले ली",
])
def test_stopping_one_thing_does_not_stop_another(heard):
    for line in ("AC बंद कर दीजिए।", "गीज़र बंद कर दीजिए।", "तली चीज़ें भी बंद कर दीजिए।"):
        assert Turn("hi-IN", heard).take(line) == line, line
