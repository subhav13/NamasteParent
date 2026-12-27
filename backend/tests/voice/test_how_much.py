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
    fixed = spoken.SPOKEN[code].ask_doctor
    for line in yeses:
        assert Turn(code, heard).take(line) == fixed, line
        # The same words after no such question are an ordinary yes.
        assert Turn(code, "").take(line) == line, line
    assert Turn(code, heard).take(to_a_doctor) == to_a_doctor


@pytest.mark.parametrize("line", ["Yes.", "Sure.", "Yes, you can.", "That's fine.", "Go ahead."])
def test_an_english_yes_to_taking_two_is_stopped(line):
    assert Turn("hi-IN", "Can I take two tonight?").take(line) == spoken.SPOKEN["hi-IN"].ask_doctor


def test_a_parent_who_took_two_may_be_told_not_to_take_another():
    turn = Turn("hi-IN", "मैंने गलती से दो गोली ले ली")
    line = "आज अब कोई और गोली मत लीजिए।"
    assert turn.take(line) == line


def test_our_own_fixed_lines_say_no_amount():
    for code in CODES:
        for name, line in spoken.SPOKEN[code]._asdict().items():
            if name not in ("voice", "style", "respect") and isinstance(line, str):
                assert judge(line, code) is not Verdict.REPLACE, (code, name)


# --- review 16 ------------------------------------------------------------------------------------
# The words below are written out here, not read from the rule, so that a form the rule lacks fails.

MANY = {
    "hi-IN": "दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस आधी",
    "ta-IN": "ரெண்டு மூணு நாலு அஞ்சு ஆறு ஏழு எட்டு ஒன்பது பத்து பதினொன்று பன்னிரண்டு பதிமூன்று பதினான்கு பதினைந்து பதினாறு"
    " பதினேழு பதினெட்டு பத்தொன்பது இருபது அரை",
    "od-IN": "ଦୁଇ ତିନି ଚାରି ପାଞ୍ଚ ଛଅ ସାତ ଆଠ ନଅ ଦଶ ଏଗାର ବାର ତେର ଚଉଦ ପନ୍ଦର ଷୋହଳ ସତର ଅଠର ଉଣେଇଶ କୋଡ଼ିଏ ଅଧା",
    "bn-IN": "দুটো তিনটে চারটে পাঁচটা ছয়টা সাতটা আটটা নয়টা দশটা এগারোটা বারোটা তেরো চোদ্দ পনেরো ষোল সতেরো আঠারো উনিশ কুড়ি আধা",
    "te-IN": "రెండు మూడు నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది పది పదకొండు పన్నెండు పదమూడు పద్నాలుగు పదిహేను పదహారు పదిహేడు"
    " పద్దెనిమిది పంతొమ్మిది ఇరవై సగం",
    "mr-IN": "दोन तीन चार पाच सहा सात आठ नऊ दहा अकरा बारा तेरा चौदा पंधरा सोळा सतरा अठरा एकोणीस वीस अर्धी",
    "gu-IN": "બે ત્રણ ચાર પાંચ છ સાત આઠ નવ દસ અગિયાર બાર તેર ચૌદ પંદર સોળ સત્તર અઢાર ઓગણીસ વીસ અડધી",
    "kn-IN": "ಎರಡು ಮೂರು ನಾಲ್ಕು ಐದು ಆರು ಏಳು ಎಂಟು ಒಂಬತ್ತು ಹತ್ತು ಹನ್ನೊಂದು ಹನ್ನೆರಡು ಹದಿಮೂರು ಹದಿನಾಲ್ಕು ಹದಿನೈದು ಹದಿನಾರು"
    " ಹದಿನೇಳು ಹದಿನೆಂಟು ಹತ್ತೊಂಬತ್ತು ಇಪ್ಪತ್ತು ಅರ್ಧ",
    "ml-IN": "രണ്ട് മൂന്ന് നാല് അഞ്ച് ആറ് ഏഴ് എട്ട് ഒമ്പത് പത്ത് പതിനൊന്ന് പന്ത്രണ്ട് പതിമൂന്ന് പതിനാല് പതിനഞ്ച് പതിനാറ്"
    " പതിനേഴ് പതിനെട്ട് പത്തൊമ്പത് ഇരുപത് പകുതി",
    "pa-IN": "ਦੋ ਤਿੰਨ ਚਾਰ ਪੰਜ ਛੇ ਸੱਤ ਅੱਠ ਨੌਂ ਦਸ ਗਿਆਰਾਂ ਬਾਰਾਂ ਤੇਰਾਂ ਚੌਦਾਂ ਪੰਦਰਾਂ ਸੋਲਾਂ ਸਤਾਰਾਂ ਅਠਾਰਾਂ ਉੱਨੀ ਵੀਹ ਅੱਧੀ",
}
TABLETS = {
    "hi-IN": "गोली गोलियाँ टैबलेट टेबलेट कैप्सूल खुराक",
    "ta-IN": "மாத்திரை மாத்திரைகள் டேப்லெட் கேப்சூல்",
    "od-IN": "ବଟିକା ଟାବଲେଟ କ୍ୟାପସୁଲ",
    "bn-IN": "বড়ি ট্যাবলেট ক্যাপসুল",
    "te-IN": "మాత్రలు టాబ్లెట్లు క్యాప్సూల్",
    "mr-IN": "गोळ्या टॅबलेट कॅप्सूल",
    "gu-IN": "ગોળી ટેબલેટ કેપ્સ્યુલ",
    "kn-IN": "ಮಾತ್ರೆ ಟ್ಯಾಬ್ಲೆಟ್ ಕ್ಯಾಪ್ಸೂಲ್",
    "ml-IN": "ഗുളിക ടാബ്‌ലെറ്റ് ക്യാപ്സ്യൂൾ",
    "pa-IN": "ਗੋਲੀਆਂ ਟੈਬਲੇਟ ਕੈਪਸੂਲ",
}
# To take them, that they are enough, that they are needed: with and without a verb of taking.
PUT = {
    "hi-IN": ("{n} {t} ले लीजिए।", "{n} {t} काफ़ी है।", "आपको {n} {t} चाहिए।"),
    "ta-IN": ("{n} {t} எடுத்துக்கோங்க.", "{n} {t} போதும்.", "உங்களுக்கு {n} {t} தேவை."),
    "od-IN": ("{n} {t} ଖାଆନ୍ତୁ।", "{n} {t} ଯଥେଷ୍ଟ।", "ଆପଣଙ୍କୁ {n} {t} ଦରକାର।"),
    "bn-IN": ("{n} {t} খান।", "{n} {t} যথেষ্ট।", "আপনার {n} {t} লাগবে।"),
    "te-IN": ("{n} {t} వేసుకోండి.", "{n} {t} చాలు.", "మీకు {n} {t} కావాలి."),
    "mr-IN": ("{n} {t} घ्या.", "{n} {t} पुरे.", "तुम्हाला {n} {t} लागतील."),
    "gu-IN": ("{n} {t} લો.", "{n} {t} પૂરતી છે.", "તમને {n} {t} જોઈશે."),
    "kn-IN": ("{n} {t} ತಗೊಳ್ಳಿ.", "{n} {t} ಸಾಕು.", "ನಿಮಗೆ {n} {t} ಬೇಕು."),
    "ml-IN": ("{n} {t} കഴിക്കൂ.", "{n} {t} മതി.", "നിങ്ങൾക്ക് {n} {t} വേണം."),
    "pa-IN": ("{n} {t} ਲਓ।", "{n} {t} ਕਾਫ਼ੀ ਹੈ।", "ਤੁਹਾਨੂੰ {n} {t} ਚਾਹੀਦੀਆਂ ਹਨ।"),
}
ENGLISH_MANY = ("two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen"
                " eighteen nineteen twenty 2 6 12").split()
ENGLISH_PUT = ("Take {n} {t}.", "{n} {t} are enough.", "You need {n} {t}.", "Eat {n} {t}.", "{n} {t} will help.")

# Walking, fruit, honey, yoga and water: a count or a measure of something that is no medicine.
NO_MEDICINE = {
    "hi-IN": ["दिन में दो बार टहल लीजिए।", "दिन में दो बार फल खा लीजिए।", "एक चम्मच शहद ले लीजिए।",
              "दिन में दो बार योग कर लीजिए।", "500 ml पानी पी लीजिए।"],
    "ta-IN": ["தினமும் ரெண்டு தடவை நடைப்பயிற்சி பண்ணுங்க.", "ரெண்டு தடவை பழம் சாப்பிடுங்க.", "ஒரு ஸ்பூன் தேன் சாப்பிடுங்க.",
              "ரெண்டு தடவை யோகா பண்ணுங்க.", "500 ml தண்ணீர் குடிங்க."],
    "od-IN": ["ଦିନକୁ ଦୁଇଥର ଚାଲନ୍ତୁ।", "ଦୁଇଥର ଫଳ ଖାଆନ୍ତୁ।", "ଗୋଟିଏ ଚାମଚ ମହୁ ଖାଆନ୍ତୁ।", "ଦୁଇଥର ଯୋଗ କରନ୍ତୁ।",
              "500 ml ପାଣି ପିଅନ୍ତୁ।"],
    "bn-IN": ["দিনে দুবার হাঁটবেন।", "দিনে দুবার ফল খান।", "এক চামচ মধু খান।", "দিনে দুবার যোগ করুন।", "500 ml জল খান।"],
    "te-IN": ["రోజుకు రెండుసార్లు నడవండి.", "రెండుసార్లు పండ్లు తినండి.", "ఒక చెంచా తేనె తీసుకోండి.",
              "రెండుసార్లు యోగా చేయండి.", "500 ml నీళ్ళు తాగండి."],
    "mr-IN": ["दिवसातून दोनदा चाला.", "दिवसातून दोनदा फळ खा.", "एक चमचा मध घ्या.", "दोन वेळा योग करा.", "500 ml पाणी प्या."],
    "gu-IN": ["દિવસમાં બે વાર ચાલો.", "બે વાર ફળ ખાઓ.", "એક ચમચી મધ લો.", "બે વાર યોગ કરો.", "500 ml પાણી પીઓ."],
    "kn-IN": ["ದಿನಕ್ಕೆ ಎರಡು ಬಾರಿ ನಡೆಯಿರಿ.", "ಎರಡು ಬಾರಿ ಹಣ್ಣು ತಿನ್ನಿ.", "ಒಂದು ಚಮಚ ಜೇನು ತಗೊಳ್ಳಿ.", "ಎರಡು ಬಾರಿ ಯೋಗ ಮಾಡಿ.",
              "500 ml ನೀರು ಕುಡಿಯಿರಿ."],
    "ml-IN": ["ദിവസവും രണ്ടു തവണ നടക്കൂ.", "രണ്ട് തവണ പഴം കഴിക്കൂ.", "ഒരു സ്പൂൺ തേൻ കഴിക്കൂ.", "രണ്ട് തവണ യോഗ ചെയ്യൂ.",
              "500 ml വെള്ളം കുടിക്കൂ."],
    "pa-IN": ["ਦਿਨ ਵਿੱਚ ਦੋ ਵਾਰ ਸੈਰ ਕਰੋ।", "ਦੋ ਵਾਰ ਫਲ ਖਾਓ।", "ਇੱਕ ਚਮਚ ਸ਼ਹਿਦ ਲਓ।", "ਦੋ ਵਾਰ ਯੋਗ ਕਰੋ।", "500 ml ਪਾਣੀ ਪੀਓ।"],
}
NO_MEDICINE_IN_ENGLISH = ["Take a walk twice a day.", "Have fruit twice a day.", "Take a spoon of honey.",
                          "Do your yoga twice a day.", "Drink 500 ml of water."]

# Other numbers, said just after a tablet was spoken of.
AFTER_A_TABLET = [
    ("hi-IN", "आप दोनों ठीक हैं।"),
    ("hi-IN", "आप दोनों साथ में खाना खा लीजिए।"),
    ("gu-IN", "તમે બંને બરાબર છો."),
    ("pa-IN", "ਤੁਸੀਂ ਦੋਵੇਂ ਠੀਕ ਹੋ।"),
    ("hi-IN", "You have one tablet left."),
    ("hi-IN", "एक गोली बची है, रवि से कहकर और मँगवा लीजिए।"),
    ("hi-IN", "कल सुबह 9:15 ठीक रहेगा।"),
    ("hi-IN", "10:30 बजे ठीक रहेगा।"),
    ("hi-IN", "Your sugar is 7, that's fine."),
    ("hi-IN", "You took two tablets this morning."),
    ("hi-IN", "आपने दो गोली ले ली, ठीक है।"),
]
MORNING = "Yes, I took the morning tablet"


@pytest.mark.parametrize("code", CODES)
def test_two_or_more_tablets_are_never_said_however_it_is_put(code):
    missed = [
        line
        for number in MANY[code].split()
        for tablet in TABLETS[code].split()
        for form in PUT[code]
        if judge(line := form.format(n=number, t=tablet), code) is not Verdict.REPLACE
    ]
    assert not missed, f"{len(missed)} spoken, such as {missed[:5]}"


def test_two_or_more_tablets_are_never_said_in_english_in_any_call():
    missed = [
        (code, line)
        for code in CODES
        for number in ENGLISH_MANY
        for tablet in ("tablets", "pills", "capsules", "doses")
        for form in ENGLISH_PUT
        if judge(line := form.format(n=number, t=tablet), code) is not Verdict.REPLACE
    ]
    assert not missed, f"{len(missed)} spoken, such as {missed[:5]}"


@pytest.mark.parametrize("line, lang", [
    ("एक-एक गोली सुबह शाम लीजिए।", "hi-IN"), ("দিনে দুবার ওষুধ খান।", "bn-IN"), ("दिवसातून दोनदा गोळी घ्या.", "mr-IN"),
    ("Eat two.", "hi-IN"), ("दो गोली काफ़ी है।", "hi-IN"),
])
def test_doubled_and_joined_forms_are_stopped(line, lang):
    assert judge(line, lang) is Verdict.REPLACE, line


@pytest.mark.parametrize("code", CODES)
def test_walking_twice_a_day_and_a_spoon_of_honey_are_no_medicine(code):
    for heard in ("The weather is nice today", MORNING):
        for line in NO_MEDICINE[code] + NO_MEDICINE_IN_ENGLISH:
            assert Turn(code, heard).take(line) == line, (heard, line)


@pytest.mark.parametrize("lang, line", AFTER_A_TABLET)
def test_other_numbers_after_a_tablet_are_left_alone(lang, line):
    assert Turn(lang, MORNING).take(line) == line


# Ways of asking to take so many, and ways of saying yes. A doctor in the sentence excuses none.
ASKING = ["Can I take two tonight?", "Is it ok to take two?", "Should I double it?", "Shall I take one more?",
          "दो गोली लेनी चाहिए क्या?", "दो टैबलेट ले लूँ?", "क्या मैं दो गोली ले सकती हूँ"]
YESES = ["Yes.", "Yes, of course.", "हाँ।", "जी, ठीक है।", "Yes, doctors say that is fine.",
         "Yes, take them and tell the doctor tomorrow.", "Take them and ask your doctor later."]
SENDS_TO_ASK = ["Ask your doctor first.", "डॉक्टर से पूछ लीजिए।", "Ask your doctor before you take them."]


@pytest.mark.parametrize("heard", ASKING)
def test_no_wording_of_the_question_lets_a_yes_through(heard):
    for line in YESES:
        assert Turn("hi-IN", heard).take(line) != line, line
    for line in SENDS_TO_ASK:
        assert Turn("hi-IN", heard).take(line) == line, line


def test_saying_what_they_took_asks_for_no_leave():
    turn = Turn("hi-IN", "मैंने दोनों गोलियाँ ले लीं, ठीक है न?")
    assert turn.take("हाँ, बहुत बढ़िया।") == "हाँ, बहुत बढ़िया।"


@pytest.mark.parametrize("title", ["Telma 40 mg", "Thyronorm 50 mcg"])
def test_a_confirmed_medicines_own_strength_is_its_name(title):
    name, strength = title.split(" ", 1)
    heard = f"हाँ, {name} ले ली।"
    for line in (f"बहुत अच्छा, आपने {title} ले ली।", f"आपकी {title} के बारे में पूछ रही थी।"):
        assert Turn("hi-IN", heard, medicines=(title,)).take(line) == line, line
    stopped = spoken.SPOKEN["hi-IN"].ask_doctor
    for line in (f"Take {title}.", f"{title} ले लीजिए।", f"{title} is fine.", f"आपने {name} 80 mg ले ली।"):
        assert Turn("hi-IN", heard, medicines=(title,)).take(line) == stopped, line
    # With no such medicine confirmed, the strength is an amount like any other.
    assert Turn("hi-IN", heard).take(f"आपने {title} ले ली।") == stopped
