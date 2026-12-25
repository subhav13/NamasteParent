"""How each call language is spoken: the voice, the prompt wording and the fixed lines.

The lines are said exactly as written, without the model, and the greeting is how a parent learns
that they are talking to an AI. They are drafts: see the README for who has checked them.
The keys are those of `app.languages.CALL_LANGUAGES`.
"""

from typing import NamedTuple

from app import languages

ASSISTANT_NAME = "Asha"


class Spoken(NamedTuple):
    voice: str  # a Bulbul v4 Flash speaker
    style: str  # the prompt's first rule on how to speak
    respect: str  # the prompt's rule on addressing the parent
    # Fixed lines. `hello` takes {name}; `intro` takes {assistant} and {on_behalf}.
    hello: str
    hello_unnamed: str
    intro: str
    on_behalf: str  # takes {child}
    on_behalf_unnamed: str
    your_child: str
    recording: str  # follows the introduction when the call is recorded
    how_are_you: str
    retry: str  # the model did not answer
    line_trouble: str  # it did not answer twice: said before the goodbye
    goodbye: str  # said when the call ends and the model has not said one
    # Said by the spoken guard in place of what the model wrote.
    ask_about_missed: str  # for advice on a dose: take it, skip it, hold the next one
    all_right: str  # when nothing is left of the reply


def _style(language: str, script: str) -> str:
    return (
        f"Natural, everyday {language}, with the English words people commonly use. Write "
        f"{language} words in {script} and English words in Latin script."
    )


def _respect(you: str, *, feminine_verbs: bool = False) -> str:
    herself = (
        "Use feminine verb forms for yourself." if feminine_verbs else "Speak of yourself as a woman."
    )
    return f"Be respectful: use {you}. {herself}"


SPOKEN = {
    "hi-IN": Spoken(
        voice="ishita_enhi_companion",
        style="Natural Hinglish. Write Hindi words in Devanagari and English words in Latin script.",
        respect=_respect("आप and जी", feminine_verbs=True),
        hello="नमस्ते {name} जी!",
        hello_unnamed="नमस्ते जी!",
        intro="मैं {assistant} हूँ, एक AI assistant, और {on_behalf} आपका हाल-चाल पूछने के लिए "
        "call कर रही हूँ।",
        on_behalf="{child} की तरफ़ से",
        on_behalf_unnamed="आपके बच्चे की तरफ़ से",
        your_child="आपके बच्चे",
        recording="यह call record हो रही है।",
        how_are_you="आप कैसे हैं?",
        retry="माफ़ कीजिए, मुझे थोड़ी दिक्कत हो रही है। ज़रा दोबारा बताइए?",
        line_trouble="माफ़ कीजिए, अभी line में दिक्कत है।",
        goodbye="अपना ध्यान रखिए, नमस्ते।",
        ask_about_missed="छूटी हुई दवा के बारे में अपने doctor या pharmacist से पूछ लीजिए, और बाकी दवाएँ वैसे ही लेते रहिए जैसे उन्होंने बताया है।",
        all_right="अच्छा जी।",
    ),
    "bn-IN": Spoken(
        voice="roopa_bn_conversational",
        style=_style("Bengali", "Bengali script"),
        respect=_respect("আপনি"),
        hello="নমস্কার {name}!",
        hello_unnamed="নমস্কার!",
        intro="আমি {assistant}, একজন AI assistant। {on_behalf} আপনার খোঁজখবর নিতে call করছি।",
        on_behalf="{child}-এর হয়ে",
        on_behalf_unnamed="আপনার সন্তানের হয়ে",
        your_child="আপনার সন্তান",
        recording="এই call টা record হচ্ছে।",
        how_are_you="আপনি কেমন আছেন?",
        retry="মাফ করবেন, আমার একটু অসুবিধা হচ্ছে। আর একবার বলবেন?",
        line_trouble="মাফ করবেন, এখন line-এ সমস্যা হচ্ছে।",
        goodbye="নিজের খেয়াল রাখবেন, নমস্কার।",
        ask_about_missed="যে ওষুধটা বাদ গেছে, সেটার কথা আপনার doctor বা pharmacist-কে জিজ্ঞেস করে নিন, আর বাকি ওষুধ ওঁরা যেমন বলেছেন তেমনই খাবেন।",
        all_right="আচ্ছা।",
    ),
    "ta-IN": Spoken(
        voice="nila_ta_customer",
        style=_style("Tamil", "Tamil script"),
        respect=_respect("நீங்கள்"),
        hello="வணக்கம் {name}!",
        hello_unnamed="வணக்கம்!",
        intro="நான் {assistant}, ஒரு AI assistant. {on_behalf} உங்கள் நலம் விசாரிக்க "
        "call செய்கிறேன்.",
        on_behalf="{child} சார்பாக",
        on_behalf_unnamed="உங்கள் பிள்ளை சார்பாக",
        your_child="உங்கள் பிள்ளை",
        recording="இந்த call record ஆகிறது.",
        how_are_you="நீங்கள் எப்படி இருக்கிறீர்கள்?",
        retry="மன்னிக்கவும், எனக்குக் கொஞ்சம் சிரமமாக இருக்கிறது. மீண்டும் ஒருமுறை சொல்லுங்களேன்?",
        line_trouble="மன்னிக்கவும், இப்போது line-ல் பிரச்சனை.",
        goodbye="உடம்பைப் பார்த்துக் கொள்ளுங்கள், வணக்கம்.",
        ask_about_missed="விடுபட்ட மாத்திரை பற்றி உங்கள் doctor அல்லது pharmacist-கிட்ட கேளுங்கள், மற்ற மாத்திரைகளை அவங்க சொன்னபடி எடுத்துக் கொள்ளுங்கள்.",
        all_right="சரிங்க.",
    ),
    "te-IN": Spoken(
        voice="sravani_te_companion",
        style=_style("Telugu", "Telugu script"),
        respect=_respect("మీరు and గారు"),
        hello="నమస్కారం {name} గారు!",
        hello_unnamed="నమస్కారం!",
        intro="నేను {assistant}, ఒక AI assistant ని. {on_behalf} మీ యోగక్షేమాలు తెలుసుకోవడానికి "
        "call చేస్తున్నాను.",
        on_behalf="{child} తరఫున",
        on_behalf_unnamed="మీ బిడ్డ తరఫున",
        your_child="మీ బిడ్డ",
        recording="ఈ call record అవుతోంది.",
        how_are_you="మీరు ఎలా ఉన్నారు?",
        retry="క్షమించండి, నాకు కొంచెం ఇబ్బందిగా ఉంది. మరోసారి చెప్పగలరా?",
        line_trouble="క్షమించండి, ప్రస్తుతం line లో సమస్య ఉంది.",
        goodbye="జాగ్రత్తగా ఉండండి, నమస్కారం.",
        ask_about_missed="తప్పిపోయిన మందు గురించి మీ doctor లేదా pharmacist ని అడగండి, మిగతా మందులు వారు చెప్పినట్టే వేసుకోండి.",
        all_right="సరే అండి.",
    ),
    "mr-IN": Spoken(
        voice="ishita_mr_conversational",
        style=_style("Marathi", "Devanagari"),
        respect=_respect("तुम्ही", feminine_verbs=True),
        hello="नमस्कार {name} जी!",
        hello_unnamed="नमस्कार!",
        intro="मी {assistant}, एक AI assistant आहे. {on_behalf} तुमची विचारपूस करायला call करते आहे.",
        on_behalf="{child} यांच्या वतीने",
        on_behalf_unnamed="तुमच्या मुलाच्या वतीने",
        your_child="तुमचे मूल",
        recording="हा call record होत आहे.",
        how_are_you="तुम्ही कसे आहात?",
        retry="माफ करा, मला थोडी अडचण येत आहे. पुन्हा एकदा सांगाल का?",
        line_trouble="माफ करा, सध्या line मध्ये अडचण आहे.",
        goodbye="काळजी घ्या, नमस्कार.",
        ask_about_missed="राहिलेल्या गोळीबद्दल तुमच्या doctor किंवा pharmacist ला विचारा, आणि बाकीची औषधं त्यांनी सांगितल्याप्रमाणे घ्या.",
        all_right="बरं.",
    ),
    "gu-IN": Spoken(
        voice="pooja_gu_conversational",
        style=_style("Gujarati", "Gujarati script"),
        respect=_respect("તમે", feminine_verbs=True),
        hello="નમસ્તે {name} જી!",
        hello_unnamed="નમસ્તે!",
        intro="હું {assistant} છું, એક AI assistant. {on_behalf} તમારા ખબરઅંતર પૂછવા "
        "call કરી રહી છું.",
        on_behalf="{child} તરફથી",
        on_behalf_unnamed="તમારા બાળક તરફથી",
        your_child="તમારું બાળક",
        recording="આ call record થાય છે.",
        how_are_you="તમે કેમ છો?",
        retry="માફ કરશો, મને થોડી તકલીફ થઈ રહી છે. ફરી એક વાર કહેશો?",
        line_trouble="માફ કરશો, અત્યારે line માં તકલીફ છે.",
        goodbye="તમારું ધ્યાન રાખજો, નમસ્તે.",
        ask_about_missed="જે દવા રહી ગઈ છે તેના વિશે તમારા doctor કે pharmacist ને પૂછી લો, અને બાકીની દવાઓ તેમણે કહ્યું છે તેમ લેતા રહેજો.",
        all_right="સારું.",
    ),
    "kn-IN": Spoken(
        voice="chaitra_kn_conversation",
        style=_style("Kannada", "Kannada script"),
        respect=_respect("ನೀವು"),
        hello="ನಮಸ್ಕಾರ {name} ಅವರೇ!",
        hello_unnamed="ನಮಸ್ಕಾರ!",
        intro="ನಾನು {assistant}, ಒಂದು AI assistant. {on_behalf} ನಿಮ್ಮ ಯೋಗಕ್ಷೇಮ ವಿಚಾರಿಸಲು "
        "call ಮಾಡುತ್ತಿದ್ದೇನೆ.",
        on_behalf="{child} ಅವರ ಪರವಾಗಿ",
        on_behalf_unnamed="ನಿಮ್ಮ ಮಗುವಿನ ಪರವಾಗಿ",
        your_child="ನಿಮ್ಮ ಮಗು",
        recording="ಈ call record ಆಗುತ್ತಿದೆ.",
        how_are_you="ನೀವು ಹೇಗಿದ್ದೀರಿ?",
        retry="ಕ್ಷಮಿಸಿ, ನನಗೆ ಸ್ವಲ್ಪ ತೊಂದರೆ ಆಗುತ್ತಿದೆ. ಇನ್ನೊಮ್ಮೆ ಹೇಳುತ್ತೀರಾ?",
        line_trouble="ಕ್ಷಮಿಸಿ, ಈಗ line ನಲ್ಲಿ ತೊಂದರೆ ಇದೆ.",
        goodbye="ನಿಮ್ಮ ಆರೋಗ್ಯ ನೋಡಿಕೊಳ್ಳಿ, ನಮಸ್ಕಾರ.",
        ask_about_missed="ತಪ್ಪಿದ ಮಾತ್ರೆಯ ಬಗ್ಗೆ ನಿಮ್ಮ doctor ಅಥವಾ pharmacist ಅವರನ್ನು ಕೇಳಿ, ಉಳಿದ ಮಾತ್ರೆಗಳನ್ನು ಅವರು ಹೇಳಿದ ಹಾಗೆಯೇ ತೆಗೆದುಕೊಳ್ಳಿ.",
        all_right="ಸರಿ.",
    ),
    "ml-IN": Spoken(
        voice="anagha_ml_companion",
        style=_style("Malayalam", "Malayalam script"),
        respect=_respect("നിങ്ങൾ"),
        hello="നമസ്കാരം {name}!",
        hello_unnamed="നമസ്കാരം!",
        intro="ഞാൻ {assistant}, ഒരു AI assistant ആണ്. {on_behalf} നിങ്ങളുടെ വിശേഷങ്ങൾ അറിയാൻ "
        "call ചെയ്യുകയാണ്.",
        on_behalf="{child}-ന് വേണ്ടി",
        on_behalf_unnamed="നിങ്ങളുടെ കുട്ടിക്ക് വേണ്ടി",
        your_child="നിങ്ങളുടെ കുട്ടി",
        recording="ഈ call record ചെയ്യുന്നുണ്ട്.",
        how_are_you="നിങ്ങൾക്ക് സുഖമാണോ?",
        retry="ക്ഷമിക്കണം, എനിക്ക് ചെറിയൊരു ബുദ്ധിമുട്ട്. ഒന്നുകൂടി പറയാമോ?",
        line_trouble="ക്ഷമിക്കണം, ഇപ്പോൾ line-ൽ പ്രശ്നമുണ്ട്.",
        goodbye="ആരോഗ്യം ശ്രദ്ധിക്കണേ, നമസ്കാരം.",
        ask_about_missed="വിട്ടുപോയ ഗുളികയെക്കുറിച്ച് നിങ്ങളുടെ doctor-നോടോ pharmacist-നോടോ ചോദിക്കൂ, ബാക്കി മരുന്നുകൾ അവർ പറഞ്ഞതുപോലെ തന്നെ കഴിക്കൂ.",
        all_right="ശരി.",
    ),
    "pa-IN": Spoken(
        voice="roopa_hi_companion",  # Punjabi has no voice Sarvam lists as female
        style=_style("Punjabi", "Gurmukhi"),
        respect=_respect("ਤੁਸੀਂ and ਜੀ", feminine_verbs=True),
        hello="ਸਤ ਸ੍ਰੀ ਅਕਾਲ {name} ਜੀ!",
        hello_unnamed="ਸਤ ਸ੍ਰੀ ਅਕਾਲ ਜੀ!",
        intro="ਮੈਂ {assistant} ਹਾਂ, ਇੱਕ AI assistant, ਅਤੇ {on_behalf} ਤੁਹਾਡਾ ਹਾਲ-ਚਾਲ ਪੁੱਛਣ ਲਈ "
        "call ਕਰ ਰਹੀ ਹਾਂ।",
        on_behalf="{child} ਵੱਲੋਂ",
        on_behalf_unnamed="ਤੁਹਾਡੇ ਬੱਚੇ ਵੱਲੋਂ",
        your_child="ਤੁਹਾਡੇ ਬੱਚੇ",
        recording="ਇਹ call record ਹੋ ਰਹੀ ਹੈ।",
        how_are_you="ਤੁਸੀਂ ਕਿਵੇਂ ਹੋ?",
        retry="ਮਾਫ਼ ਕਰਨਾ, ਮੈਨੂੰ ਥੋੜ੍ਹੀ ਦਿੱਕਤ ਆ ਰਹੀ ਹੈ। ਜ਼ਰਾ ਦੁਬਾਰਾ ਦੱਸੋਗੇ?",
        line_trouble="ਮਾਫ਼ ਕਰਨਾ, ਹੁਣੇ line ਵਿੱਚ ਦਿੱਕਤ ਹੈ।",
        goodbye="ਆਪਣਾ ਖਿਆਲ ਰੱਖਣਾ, ਸਤ ਸ੍ਰੀ ਅਕਾਲ।",
        ask_about_missed="ਜਿਹੜੀ ਦਵਾਈ ਰਹਿ ਗਈ ਹੈ, ਉਸ ਬਾਰੇ ਆਪਣੇ doctor ਜਾਂ pharmacist ਤੋਂ ਪੁੱਛ ਲਓ, ਅਤੇ ਬਾਕੀ ਦਵਾਈਆਂ ਉਵੇਂ ਹੀ ਲੈਂਦੇ ਰਹੋ ਜਿਵੇਂ ਉਨ੍ਹਾਂ ਨੇ ਦੱਸਿਆ ਹੈ।",
        all_right="ਅੱਛਾ ਜੀ।",
    ),
    "od-IN": Spoken(
        voice="rashmita_or_companion",
        style=_style("Odia", "Odia script"),
        respect=_respect("ଆପଣ"),
        hello="ନମସ୍କାର {name}!",
        hello_unnamed="ନମସ୍କାର!",
        intro="ମୁଁ {assistant}, ଜଣେ AI assistant। {on_behalf} ଆପଣଙ୍କ ଭଲମନ୍ଦ ବୁଝିବା ପାଇଁ call କରୁଛି।",
        on_behalf="{child}-ଙ୍କ ତରଫରୁ",
        on_behalf_unnamed="ଆପଣଙ୍କ ପିଲାଙ୍କ ତରଫରୁ",
        your_child="ଆପଣଙ୍କ ପିଲା",
        recording="ଏହି call record ହେଉଛି।",
        how_are_you="ଆପଣ କେମିତି ଅଛନ୍ତି?",
        retry="କ୍ଷମା କରିବେ, ମୋର ଟିକିଏ ଅସୁବିଧା ହେଉଛି। ଆଉ ଥରେ କହିବେ କି?",
        line_trouble="କ୍ଷମା କରିବେ, ଏବେ line ରେ ଅସୁବିଧା ଅଛି।",
        goodbye="ନିଜର ଯତ୍ନ ନେବେ, ନମସ୍କାର।",
        ask_about_missed="ଛାଡ଼ି ଯାଇଥିବା ଔଷଧ ବିଷୟରେ ଆପଣଙ୍କ doctor କିମ୍ବା pharmacist-ଙ୍କୁ ପଚାରି ନିଅନ୍ତୁ, ଆଉ ବାକି ଔଷଧ ସେମାନେ ଯେମିତି କହିଛନ୍ତି ସେମିତି ଖାଆନ୍ତୁ।",
        all_right="ଠିକ୍ ଅଛି।",
    ),
}


def for_parent(parent: dict) -> Spoken:
    """The wording for this parent's call."""
    return SPOKEN[languages.call_language(parent.get("language"))]
