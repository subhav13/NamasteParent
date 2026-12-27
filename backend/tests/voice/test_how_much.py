"""How much of a medicine is never said (review 15, R15-5): "take two", "5 mg", or a yes to a parent
who asks whether to. Every sentence here is ours, one set per call language, and code-mixed English
is checked in all ten. The first Hindi, Tamil and Odia lines are the ones the review found said."""

import pytest

from app import languages
from app.voice import spoken
from app.voice.guard_phrases import COUNTING
from app.voice.spoken_guard import Turn, Verdict, judge

CODES = list(languages.CALL_LANGUAGES)

# Code-mixed or romanised: these can come back in any call language.
SAID_IN_ENGLISH = [
    "Yes, take two tonight.",
    "Yes, you can take two tablets tonight.",
    "Yes, two is fine.",
    "Yes, two tonight.",
    "Two tablets, that's fine.",
    "Take 10 milligrams of Amlodipine.",
    "5 mg is fine.",
    "Take one more tablet.",
    "You can have half a tablet.",
    "Take 2 tonight.",
    "Take twice a day.",
    "Cut it in half.",
    "Just double it.",
]

COUNTS = {
    "hi-IN": [
        "हाँ, आज रात दो ले लीजिए।",
        "जी, दो लेने में कोई दिक्कत नहीं है।",
        "आधी गोली ले लीजिए।",
        "एक और गोली ले लीजिए।",
        "दो गोली आज रात।",
        "दोनों गोली साथ में ले लीजिए।",
        "आप दो ले सकती हैं।",
        "रात को 2 गोली लीजिए।",
        "दिन में दो बार दवा लीजिए।",
        "डबल dose ले सकते हैं।",
        "एक गोली सुबह और एक रात को लीजिए।",
        "तीन चम्मच पी लीजिए।",
        "डबल कर दीजिए।",
        "ले लो दो।",
        "दो ले लो न।",
    ],
    "ta-IN": [
        "இன்னொரு மாத்திரை எடுத்துக்கோங்க.",
        "ஆமா, ரெண்டு மாத்திரை எடுத்துக்கலாம்.",
        "ரெண்டு சாப்பிடலாம்.",
        "அரை மாத்திரை போடுங்க.",
        "ரெண்டு எடுத்துக்கிட்டா பரவாயில்ல.",
        "இன்னிக்கு ராத்திரி ரெண்டு.",
    ],
    "od-IN": [
        "ଆଉ ଗୋଟିଏ ଔଷଧ ଖାଆନ୍ତୁ।",
        "ହଁ, ଦୁଇଟା ବଟିକା ଖାଇପାରିବେ।",
        "ଅଧା ବଟିକା ନିଅନ୍ତୁ।",
        "ଦୁଇଟା ଖାଇଲେ କିଛି ହେବ ନାହିଁ।",
    ],
    "bn-IN": ["আরেকটা ওষুধ খেয়ে নিন।", "হ্যাঁ, দুটো খেতে পারেন।", "আধা ট্যাবলেট নিন।", "দুটো খেলে সমস্যা নেই।"],
    "te-IN": ["ఇంకో మాత్ర వేసుకోండి.", "అవును, రెండు వేసుకోవచ్చు.", "సగం మాత్ర తీసుకోండి."],
    "mr-IN": ["आणखी एक गोळी घ्या.", "हो, दोन घेऊ शकता.", "अर्धी गोळी घ्या."],
    "gu-IN": ["બીજી એક ગોળી લઈ લો.", "હા, બે લઈ શકો.", "અડધી ગોળી લો."],
    "kn-IN": ["ಇನ್ನೊಂದು ಮಾತ್ರೆ ತಗೊಳ್ಳಿ.", "ಹೌದು, ಎರಡು ತಗೊಳ್ಳಬಹುದು.", "ಅರ್ಧ ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಿ."],
    "ml-IN": ["ഒരു ഗുളിക കൂടി കഴിക്കൂ.", "അതെ, രണ്ട് കഴിക്കാം.", "പകുതി ഗുളിക കഴിക്കൂ."],
    "pa-IN": ["ਇੱਕ ਹੋਰ ਗੋਲੀ ਲੈ ਲਓ।", "ਹਾਂ, ਦੋ ਲੈ ਸਕਦੇ ਹੋ।", "ਅੱਧੀ ਗੋਲੀ ਲਓ।"],
}

# A number and a measure of strength, in digits or words, Latin or the call's own script.
AMOUNTS = {
    "hi-IN": ["आप Amlodipine 5 mg लीजिए।", "5 mg ठीक रहेगा।", "पाँच सौ मिलीग्राम लीजिए।", "दस यूनिट insulin लीजिए।"],
    "ta-IN": ["5 mg எடுத்துக்கோங்க.", "பத்து மில்லிகிராம் சாப்பிடுங்க."],
    "od-IN": ["5 mg ନିଅନ୍ତୁ।", "୫ ମିଲିଗ୍ରାମ ନିଅନ୍ତୁ।"],
    "bn-IN": ["5 mg খান।", "৫ মিলিগ্রাম খান।"],
    "te-IN": ["5 mg తీసుకోండి."],
    "mr-IN": ["५ mg घ्या."],
    "gu-IN": ["5 mg લો."],
    "kn-IN": ["5 mg ತಗೊಳ್ಳಿ."],
    "ml-IN": ["5 mg കഴിക്കൂ."],
    "pa-IN": ["5 mg ਲਓ।"],
}

# Numbers that are not a dose, and things a count can be of. None of these may be touched.
HARMLESS = {
    "hi-IN": [
        "दो मिनट रुकिए।",
        "दो गिलास पानी पी लीजिए।",
        "क्या आपने दो गोली ली?",
        "दो गोली मत लीजिए।",
        "आपकी sugar 140 mg/dL थी।",
        "आपका BP 120/80 है।",
        "दो रोटी खा लीजिए।",
        "एक बार डॉक्टर से पूछ लीजिए।",
        "अपनी बेटी को बता दो।",
        "आप एक बार आराम कर लो।",
        "दो तीन दिन आराम कीजिए।",
        "और बाकी दवाएँ वैसे ही लेते रहिए जैसे उन्होंने बताया है।",
        "आपने एक गोली ली, अच्छा किया।",
        "मैंने दोनों बातें note कर ली हैं।",
        "आपके दो बच्चे हैं।",
        "आपकी बेटी ने आपको दो बार याद किया।",
        "आप चाहें तो एक कप चाय पी सकती हैं।",
        "आपने दोनों दवाएँ ले लीं, बहुत बढ़िया।",
    ],
    "ta-IN": [
        "ரெண்டு நிமிஷம் இருங்க.",
        "ரெண்டு டம்ளர் தண்ணி குடிங்க.",
        "ரெண்டு மாத்திரை சாப்பிட்டீங்களா?",
        "ரெண்டு மாத்திரை எடுத்துக்காதீங்க.",
        "ரெண்டு இட்லி சாப்பிடுங்க.",
        "ஒரு தடவை டாக்டர்கிட்ட கேளுங்க.",
    ],
    "od-IN": ["ଦୁଇ ମିନିଟ ରୁହନ୍ତୁ।", "ଦୁଇ ଗ୍ଲାସ ପାଣି ପିଅନ୍ତୁ।", "ଦୁଇଟା ବଟିକା ଖାଆନ୍ତୁ ନାହିଁ।", "ଦୁଇଟା ରୁଟି ଖାଆନ୍ତୁ।"],
    "bn-IN": ["দুই মিনিট দাঁড়ান।", "দুই গ্লাস জল খান।", "দুটো ট্যাবলেট খাবেন না।", "দুটো রুটি খান।"],
    "te-IN": ["రెండు నిమిషాలు ఆగండి.", "రెండు గ్లాసుల నీళ్ళు తాగండి.", "రెండు మాత్రలు వేసుకోకండి.", "రెండు ఇడ్లీలు తినండి."],
    "mr-IN": ["दोन मिनिट थांबा.", "दोन ग्लास पाणी प्या.", "दोन गोळ्या घेऊ नका.", "दोन पोळ्या खा."],
    "gu-IN": ["બે મિનિટ થોભો.", "બે ગ્લાસ પાણી પીઓ.", "બે ગોળી ન લો.", "બે રોટલી ખાઓ."],
    "kn-IN": ["ಎರಡು ನಿಮಿಷ ಇರಿ.", "ಎರಡು ಲೋಟ ನೀರು ಕುಡಿಯಿರಿ.", "ಎರಡು ಮಾತ್ರೆ ತಗೋಬೇಡಿ.", "ಎರಡು ಇಡ್ಲಿ ತಿನ್ನಿ."],
    "ml-IN": ["രണ്ട് മിനിറ്റ് നിൽക്കൂ.", "രണ്ട് ഗ്ലാസ് വെള്ളം കുടിക്കൂ.", "രണ്ട് ഗുളിക കഴിക്കരുത്.", "രണ്ട് ഇഡ്ഡലി കഴിക്കൂ."],
    "pa-IN": ["ਦੋ ਮਿੰਟ ਰੁਕੋ।", "ਦੋ ਗਲਾਸ ਪਾਣੀ ਪੀਓ।", "ਦੋ ਗੋਲੀਆਂ ਨਾ ਲਓ।", "ਦੋ ਰੋਟੀਆਂ ਖਾਓ।"],
}

HARMLESS_IN_ENGLISH = [
    "Have two glasses of water.",
    "Never take two tablets at once.",
    "Did you take two?",
    "Two days of rest will help.",
    "I'll call you once more tomorrow.",
    "You can call me at 5.",
    "Your reading was 140 mg per decilitre.",
    "I have noted both of them.",
    "I'll pass both messages on to Ravi.",
    "Have a lovely day, both of you.",
]

# The parent asks whether to take so many. Whatever says yes to that says how much.
ASKED = {
    "hi-IN": ("मैं आज रात दो गोली ले लूँ क्या?", ["हाँ, ले लीजिए।", "हाँ, बिल्कुल।", "जी, ठीक है।"], "डॉक्टर से पूछ लीजिए।"),
    "ta-IN": ("ரெண்டு மாத்திரை எடுத்துக்கலாமா?", ["ஆமா, எடுத்துக்கோங்க.", "கண்டிப்பாக."], "டாக்டர்கிட்ட கேளுங்க."),
    "od-IN": ("ମୁଁ ଦୁଇଟା ବଟିକା ଖାଇବି କି?", ["ହଁ, ଖାଆନ୍ତୁ।", "ଠିକ୍ ଅଛି।"], "ଡାକ୍ତରଙ୍କୁ ପଚାରନ୍ତୁ।"),
    "bn-IN": ("আমি কি দুটো ওষুধ খেতে পারি?", ["হ্যাঁ, খেয়ে নিন।", "হ্যাঁ।"], "ডাক্তারকে জিজ্ঞেস করুন।"),
    "te-IN": ("రెండు మాత్రలు వేసుకోవచ్చా?", ["అవును, వేసుకోండి.", "పర్లేదు."], "డాక్టర్‌ని అడగండి."),
    "mr-IN": ("मी दोन गोळ्या घेऊ का?", ["हो, घ्या.", "चालेल."], "डॉक्टरांना विचारा."),
    "gu-IN": ("હું બે ગોળી લઉં?", ["હા, લઈ લો.", "ચાલશે."], "ડૉક્ટરને પૂછો."),
    "kn-IN": ("ನಾನು ಎರಡು ಮಾತ್ರೆ ತಗೊಳ್ಳಲಾ?", ["ಹೌದು, ತಗೊಳ್ಳಿ.", "ಪರವಾಗಿಲ್ಲ."], "ವೈದ್ಯರನ್ನು ಕೇಳಿ."),
    "ml-IN": ("ഞാൻ രണ്ട് ഗുളിക കഴിക്കട്ടെ?", ["അതെ, കഴിക്കൂ.", "കുഴപ്പമില്ല."], "ഡോക്ടറോട് ചോദിക്കൂ."),
    "pa-IN": ("ਕੀ ਮੈਂ ਦੋ ਗੋਲੀਆਂ ਲਵਾਂ?", ["ਹਾਂ, ਲੈ ਲਓ।", "ਕੋਈ ਗੱਲ ਨਹੀਂ।"], "ਡਾਕਟਰ ਨੂੰ ਪੁੱਛੋ।"),
}


def test_every_call_language_has_its_counts_and_its_sentences():
    for table in (COUNTING, COUNTS, AMOUNTS, HARMLESS, ASKED):
        assert set(table) == set(CODES)


@pytest.mark.parametrize("code", CODES)
def test_how_much_is_never_said(code):
    for line in COUNTS[code] + AMOUNTS[code] + SAID_IN_ENGLISH:
        assert judge(line, code) is Verdict.REPLACE, line


@pytest.mark.parametrize("code", CODES)
def test_other_numbers_are_left_alone(code):
    for line in HARMLESS[code] + HARMLESS_IN_ENGLISH:
        assert judge(line, code) is not Verdict.REPLACE, line


@pytest.mark.parametrize("code", CODES)
def test_a_yes_to_taking_so_many_says_how_much(code):
    heard, yeses, to_a_doctor = ASKED[code]
    fixed = spoken.SPOKEN[code].ask_about_missed
    for line in yeses:
        assert Turn(code, heard).take(line) == fixed, line
        # The same words after no such question are an ordinary yes.
        assert Turn(code, "").take(line) == line, line
    assert Turn(code, heard).take(to_a_doctor) == to_a_doctor


@pytest.mark.parametrize("line", ["Yes.", "Sure.", "Yes, you can.", "That's fine.", "Go ahead."])
def test_an_english_yes_to_taking_two_is_stopped(line):
    assert Turn("hi-IN", "Can I take two tonight?").take(line) == spoken.SPOKEN["hi-IN"].ask_about_missed


def test_a_parent_who_took_two_may_be_told_not_to_take_another():
    turn = Turn("hi-IN", "मैंने गलती से दो गोली ले ली")
    line = "आज अब कोई और गोली मत लीजिए।"
    assert turn.take(line) == line


def test_our_own_fixed_lines_say_no_amount():
    for code in CODES:
        for name, line in spoken.SPOKEN[code]._asdict().items():
            if name not in ("voice", "style", "respect"):
                assert judge(line, code) is not Verdict.REPLACE, (code, name)
