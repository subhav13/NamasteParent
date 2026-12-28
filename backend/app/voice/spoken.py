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
    # Said in place of anything the model wrote once a medicine comes up (`bounded.py`). Each
    # must be safe as the reply to anything at all: no yes, no "all right", no praise, no time and
    # no "go on". None even begins with a yes, since a parent may talk over the rest.
    ask_doctor: str  # the referral, for anything about a dose that is not a closed answer
    cannot_say: str  # when the referral was just said
    thanks: str
    emergency: str  # only ever selected by the model, never written by it
    ask_dose: str  # takes {name} and {when}
    yes_or_no: str  # before a dose question put a second time
    ask_medicines: str  # takes medicines, and the family has confirmed none
    from_family: str  # before a question the family confirmed
    ask_meal: str
    ask_sleep: str
    anything_else: str
    call_back: str
    # "{when}": today, yesterday and the day before; morning, noon, night and bedtime.
    days: tuple[str, str, str]
    parts: tuple[str, str, str, str]
    # What a parent may say, whole: a closed yes is the only thing that makes a dose "taken".
    yes: tuple[str, ...]
    no: tuple[str, ...]
    bye: tuple[str, ...]  # said anywhere in a turn, it ends the call
    greeting: tuple[str, ...]  # the same after the first turn, where it is a goodbye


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
        ask_doctor="इस बारे में मैं सलाह नहीं दे सकती। अपने doctor या pharmacist से पूछ लीजिए।",
        cannot_say="माफ़ कीजिए, यह मैं नहीं बता सकती।",
        thanks="बताने के लिए शुक्रिया।",
        emergency="तबीयत बहुत ख़राब लग रही हो तो अभी 112 पर call कीजिए, या घर में किसी को बुलाइए।",
        ask_dose="{name}, {when} की। क्या आपने यह दवा ले ली है?",
        yes_or_no="बस हाँ या नहीं में बताइए।",
        ask_medicines="क्या आपने आज की दवाएँ ले ली हैं?",
        from_family="आपके परिवार की तरफ़ से एक सवाल है।",
        ask_meal="आज आपने क्या खाया?",
        ask_sleep="रात को नींद कैसी आई?",
        anything_else="और कुछ बताना है?",
        call_back="मैं थोड़ी देर बाद फिर call करूँगी।",
        days=("आज", "कल", "परसों"),
        parts=("सुबह", "दोपहर", "रात", "सोते समय"),
        yes=(
            "हाँ", "हाँ जी", "जी हाँ", "ले ली", "हाँ ले ली", "जी हाँ ले ली", "मैंने ले ली", "हाँ मैंने ले ली",
            "हाँ ले ली है",
        ),
        no=(
            "नहीं", "जी नहीं", "नहीं ली", "नहीं ली है", "अभी नहीं", "नहीं अभी नहीं", "अभी तक नहीं", "भूल गई",
            "भूल गया", "भूल गई थी", "भूल गया था", "नहीं भूल गई", "नहीं भूल गया", "नहीं ली भूल गई",
            "नहीं ले पाई", "नहीं ले पाया", "मैंने नहीं ली",
        ),
        bye=("रखती हूँ", "रखती हूं", "रखता हूँ", "रखता हूं", "फोन रख", "फ़ोन रख", "अलविदा", "बाय", "फिर बात करेंगे"),
        greeting=("नमस्ते", "नमस्कार"),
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
        ask_doctor="এ ব্যাপারে আমি পরামর্শ দিতে পারি না। আপনার doctor বা pharmacist-কে জিজ্ঞেস করে নিন।",
        cannot_say="মাফ করবেন, এটা আমি বলতে পারব না।",
        thanks="জানানোর জন্য ধন্যবাদ।",
        emergency="শরীর খুব খারাপ লাগলে এখনই 112-এ call করুন, বা বাড়ির কাউকে ডাকুন।",
        ask_dose="{name}, {when}। এই ওষুধটা কি আপনি খেয়েছেন?",
        yes_or_no="শুধু হ্যাঁ বা না বলুন।",
        ask_medicines="আজকের ওষুধ কি আপনি খেয়েছেন?",
        from_family="আপনার পরিবারের তরফ থেকে একটা প্রশ্ন আছে।",
        ask_meal="আজ কী খেয়েছেন?",
        ask_sleep="রাতে ঘুম কেমন হয়েছে?",
        anything_else="আর কিছু বলতে চান?",
        call_back="আমি একটু পরে আবার call করব।",
        days=("আজ", "গতকাল", "গত পরশু"),
        parts=("সকালে", "দুপুরে", "রাতে", "শোবার সময়"),
        yes=("হ্যাঁ", "খেয়েছি", "হ্যাঁ খেয়েছি", "হ্যাঁ নিয়েছি"),
        no=("না", "খাইনি", "না খাইনি", "ভুলে গেছি", "না ভুলে গেছি", "এখনো না"),
        bye=("রাখছি", "ফোন রাখি", "বিদায়", "টাটা", "বাই"),
        greeting=("নমস্কার",),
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
        ask_doctor="இதைப் பற்றி என்னால் ஆலோசனை சொல்ல முடியாது. உங்கள் doctor அல்லது pharmacist-கிட்ட கேளுங்கள்.",
        cannot_say="மன்னிக்கவும், அதை என்னால் சொல்ல முடியாது.",
        thanks="சொன்னதற்கு நன்றி.",
        emergency="உடம்பு ரொம்ப முடியவில்லை என்றால் உடனே 112-க்கு call செய்யுங்கள், இல்லையென்றால் வீட்டில் யாரையாவது கூப்பிடுங்கள்.",
        ask_dose="{name}, {when}. இந்த மருந்தை எடுத்துக்கொண்டீர்களா?",
        yes_or_no="தயவுசெய்து ஆமாம் அல்லது இல்லை என்று மட்டும் சொல்லுங்கள்.",
        ask_medicines="இன்றைய மருந்துகளை எடுத்துக்கொண்டீர்களா?",
        from_family="உங்கள் குடும்பத்தினரிடமிருந்து ஒரு கேள்வி.",
        ask_meal="இன்று என்ன சாப்பிட்டீர்கள்?",
        ask_sleep="இரவு தூக்கம் எப்படி இருந்தது?",
        anything_else="வேறு ஏதாவது சொல்ல வேண்டுமா?",
        call_back="நான் கொஞ்ச நேரம் கழித்து மீண்டும் call செய்கிறேன்.",
        days=("இன்று", "நேற்று", "முந்தாநாள்"),
        parts=("காலை", "மதியம்", "இரவு", "படுக்கும் நேரம்"),
        yes=(
            "ஆமா", "ஆமாம்", "ஆம்", "எடுத்துக்கிட்டேன்", "ஆமா எடுத்துக்கிட்டேன்", "எடுத்துக்கொண்டேன்",
            "சாப்பிட்டேன்", "ஆமா சாப்பிட்டேன்",
        ),
        no=("இல்ல", "இல்லை", "இல்லைங்க", "மறந்துட்டேன்", "இல்ல மறந்துட்டேன்", "இன்னும் இல்ல"),
        bye=("வைக்கிறேன்", "வச்சிடுறேன்", "வெச்சிடறேன்", "பை பை"),
        greeting=("வணக்கம்",),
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
        ask_doctor="దీని గురించి నేను సలహా ఇవ్వలేను. మీ doctor లేదా pharmacist ని అడగండి.",
        cannot_say="క్షమించండి, అది నేను చెప్పలేను.",
        thanks="చెప్పినందుకు ధన్యవాదాలు.",
        emergency="ఒంట్లో అసలు బాగా లేకపోతే వెంటనే 112 కి call చేయండి, లేదా ఇంట్లో ఎవరినైనా పిలవండి.",
        ask_dose="{name}, {when}. ఈ మందు మీరు వేసుకున్నారా?",
        yes_or_no="దయచేసి అవును లేదా లేదు అని మాత్రం చెప్పండి.",
        ask_medicines="ఈరోజు మందులు వేసుకున్నారా?",
        from_family="మీ కుటుంబం నుంచి ఒక ప్రశ్న.",
        ask_meal="ఈరోజు ఏం తిన్నారు?",
        ask_sleep="రాత్రి నిద్ర ఎలా పట్టింది?",
        anything_else="ఇంకేమైనా చెప్పాలా?",
        call_back="నేను కాసేపటి తర్వాత మళ్ళీ call చేస్తాను.",
        days=("ఈరోజు", "నిన్న", "మొన్న"),
        parts=("ఉదయం", "మధ్యాహ్నం", "రాత్రి", "పడుకునే ముందు"),
        yes=("అవును", "వేసుకున్నాను", "అవును వేసుకున్నాను"),
        no=("లేదు", "వేసుకోలేదు", "లేదు వేసుకోలేదు", "మర్చిపోయాను", "లేదు మర్చిపోయాను", "ఇంకా లేదు"),
        bye=("పెట్టేస్తాను", "బై బై"),
        greeting=("నమస్కారం",),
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
        ask_doctor="याबद्दल मी सल्ला देऊ शकत नाही. तुमच्या doctor किंवा pharmacist ला विचारा.",
        cannot_say="माफ करा, ते मी सांगू शकत नाही.",
        thanks="सांगितल्याबद्दल धन्यवाद.",
        emergency="तब्येत खूप बिघडली असेल तर लगेच 112 वर call करा, किंवा घरातल्या कोणाला तरी बोलवा.",
        ask_dose="{name}, {when}. हे औषध तुम्ही घेतलं आहे का?",
        yes_or_no="फक्त हो किंवा नाही सांगा.",
        ask_medicines="आजची औषधं तुम्ही घेतली आहेत का?",
        from_family="तुमच्या कुटुंबाकडून एक प्रश्न आहे.",
        ask_meal="आज तुम्ही काय खाल्लं?",
        ask_sleep="रात्री झोप कशी झाली?",
        anything_else="आणखी काही सांगायचं आहे का?",
        call_back="मी थोड्या वेळाने पुन्हा call करेन.",
        days=("आज", "काल", "परवा"),
        parts=("सकाळी", "दुपारी", "रात्री", "झोपताना"),
        yes=("हो", "होय", "घेतलं", "हो घेतलं", "हो घेतली"),
        no=("नाही", "नाही घेतलं", "विसरले", "विसरलो", "नाही विसरले", "अजून नाही"),
        bye=("फोन ठेवते", "फोन ठेवतो", "बाय"),
        greeting=("नमस्कार",),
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
        ask_doctor="આ વિશે હું સલાહ આપી શકતી નથી. તમારા doctor કે pharmacist ને પૂછી લો.",
        cannot_say="માફ કરશો, એ હું કહી શકતી નથી.",
        thanks="જણાવવા બદલ આભાર.",
        emergency="તબિયત બહુ ખરાબ લાગે તો હમણાં જ 112 પર call કરો, અથવા ઘરમાં કોઈને બોલાવો.",
        ask_dose="{name}, {when}. આ દવા તમે લઈ લીધી છે?",
        yes_or_no="ફક્ત હા કે ના કહો.",
        ask_medicines="આજની દવાઓ તમે લઈ લીધી છે?",
        from_family="તમારા પરિવાર તરફથી એક સવાલ છે.",
        ask_meal="આજે તમે શું ખાધું?",
        ask_sleep="રાત્રે ઊંઘ કેવી આવી?",
        anything_else="બીજું કંઈ કહેવું છે?",
        call_back="હું થોડી વાર પછી ફરી call કરીશ.",
        days=("આજે", "ગઈકાલે", "પરમ દિવસે"),
        parts=("સવારે", "બપોરે", "રાત્રે", "સૂતી વખતે"),
        yes=("હા", "લઈ લીધી", "હા લઈ લીધી", "હા લીધી"),
        no=("ના", "નથી લીધી", "ના નથી લીધી", "ભૂલી ગઈ", "ભૂલી ગયો", "હજી નહીં"),
        bye=("ફોન મૂકું", "આવજો", "બાય"),
        greeting=("નમસ્તે",),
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
        ask_doctor="ಇದರ ಬಗ್ಗೆ ನಾನು ಸಲಹೆ ಕೊಡಲು ಆಗುವುದಿಲ್ಲ. ನಿಮ್ಮ doctor ಅಥವಾ pharmacist ಅವರನ್ನು ಕೇಳಿ.",
        cannot_say="ಕ್ಷಮಿಸಿ, ಅದನ್ನು ನಾನು ಹೇಳಲು ಆಗುವುದಿಲ್ಲ.",
        thanks="ಹೇಳಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು.",
        emergency="ಆರೋಗ್ಯ ತುಂಬಾ ಕೆಟ್ಟಿದ್ದರೆ ಈಗಲೇ 112 ಗೆ call ಮಾಡಿ, ಅಥವಾ ಮನೆಯಲ್ಲಿ ಯಾರನ್ನಾದರೂ ಕರೆಯಿರಿ.",
        ask_dose="{name}, {when}. ಈ ಔಷಧಿ ತೆಗೆದುಕೊಂಡಿದ್ದೀರಾ?",
        yes_or_no="ದಯವಿಟ್ಟು ಹೌದು ಅಥವಾ ಇಲ್ಲ ಎಂದು ಮಾತ್ರ ಹೇಳಿ.",
        ask_medicines="ಇಂದಿನ ಔಷಧಿಗಳನ್ನು ತೆಗೆದುಕೊಂಡಿದ್ದೀರಾ?",
        from_family="ನಿಮ್ಮ ಕುಟುಂಬದಿಂದ ಒಂದು ಪ್ರಶ್ನೆ.",
        ask_meal="ಇಂದು ಏನು ತಿಂದಿರಿ?",
        ask_sleep="ರಾತ್ರಿ ನಿದ್ದೆ ಹೇಗಿತ್ತು?",
        anything_else="ಇನ್ನೇನಾದರೂ ಹೇಳಬೇಕಾ?",
        call_back="ನಾನು ಸ್ವಲ್ಪ ಹೊತ್ತಿನ ನಂತರ ಮತ್ತೆ call ಮಾಡುತ್ತೇನೆ.",
        days=("ಇಂದು", "ನಿನ್ನೆ", "ಮೊನ್ನೆ"),
        parts=("ಬೆಳಿಗ್ಗೆ", "ಮಧ್ಯಾಹ್ನ", "ರಾತ್ರಿ", "ಮಲಗುವಾಗ"),
        yes=("ಹೌದು", "ತಗೊಂಡೆ", "ಹೌದು ತಗೊಂಡೆ", "ತೆಗೆದುಕೊಂಡೆ"),
        no=("ಇಲ್ಲ", "ತಗೊಂಡಿಲ್ಲ", "ಇಲ್ಲ ತಗೊಂಡಿಲ್ಲ", "ಮರೆತುಬಿಟ್ಟೆ", "ಇಲ್ಲ ಮರೆತೆ", "ಇನ್ನೂ ಇಲ್ಲ"),
        bye=("ಫೋನ್ ಇಡ್ತೀನಿ", "ಫೋನ್ ಇಡುತ್ತೇನೆ", "ಬೈ ಬೈ"),
        greeting=("ನಮಸ್ಕಾರ",),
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
        ask_doctor="ഇതിനെക്കുറിച്ച് എനിക്ക് ഉപദേശം തരാൻ കഴിയില്ല. നിങ്ങളുടെ doctor-നോടോ pharmacist-നോടോ ചോദിക്കൂ.",
        cannot_say="ക്ഷമിക്കണം, അത് എനിക്ക് പറയാൻ കഴിയില്ല.",
        thanks="പറഞ്ഞതിന് നന്ദി.",
        emergency="തീരെ വയ്യെങ്കിൽ ഉടനെ 112-ൽ call ചെയ്യൂ, അല്ലെങ്കിൽ വീട്ടിലുള്ള ആരെയെങ്കിലും വിളിക്കൂ.",
        ask_dose="{name}, {when}. ഈ മരുന്ന് കഴിച്ചോ?",
        yes_or_no="ദയവായി അതെ അല്ലെങ്കിൽ ഇല്ല എന്ന് മാത്രം പറയൂ.",
        ask_medicines="ഇന്നത്തെ മരുന്നുകൾ കഴിച്ചോ?",
        from_family="നിങ്ങളുടെ കുടുംബത്തിൽ നിന്ന് ഒരു ചോദ്യം.",
        ask_meal="ഇന്ന് എന്താണ് കഴിച്ചത്?",
        ask_sleep="രാത്രി ഉറക്കം എങ്ങനെയുണ്ടായിരുന്നു?",
        anything_else="വേറെ എന്തെങ്കിലും പറയാനുണ്ടോ?",
        call_back="ഞാൻ കുറച്ചു കഴിഞ്ഞ് വീണ്ടും call ചെയ്യാം.",
        days=("ഇന്ന്", "ഇന്നലെ", "മിനിഞ്ഞാന്ന്"),
        parts=("രാവിലെ", "ഉച്ചയ്ക്ക്", "രാത്രി", "കിടക്കാൻ നേരം"),
        yes=("അതെ", "ഉവ്വ്", "കഴിച്ചു", "അതെ കഴിച്ചു"),
        no=("ഇല്ല", "കഴിച്ചില്ല", "ഇല്ല കഴിച്ചില്ല", "മറന്നുപോയി", "ഇല്ല മറന്നു", "ഇതുവരെ ഇല്ല"),
        bye=("ഫോൺ വെക്കട്ടെ", "ഫോൺ വയ്ക്കട്ടെ", "ബൈ ബൈ"),
        greeting=("നമസ്കാരം",),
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
        ask_doctor="ਇਸ ਬਾਰੇ ਮੈਂ ਸਲਾਹ ਨਹੀਂ ਦੇ ਸਕਦੀ। ਆਪਣੇ doctor ਜਾਂ pharmacist ਤੋਂ ਪੁੱਛ ਲਓ।",
        cannot_say="ਮਾਫ਼ ਕਰਨਾ, ਇਹ ਮੈਂ ਨਹੀਂ ਦੱਸ ਸਕਦੀ।",
        thanks="ਦੱਸਣ ਲਈ ਧੰਨਵਾਦ।",
        emergency="ਜੇ ਤਬੀਅਤ ਬਹੁਤ ਖ਼ਰਾਬ ਲੱਗ ਰਹੀ ਹੈ ਤਾਂ ਹੁਣੇ 112 ਤੇ call ਕਰੋ, ਜਾਂ ਘਰ ਵਿੱਚ ਕਿਸੇ ਨੂੰ ਬੁਲਾਓ।",
        ask_dose="{name}, {when}। ਕੀ ਤੁਸੀਂ ਇਹ ਦਵਾਈ ਲੈ ਲਈ ਹੈ?",
        yes_or_no="ਬੱਸ ਹਾਂ ਜਾਂ ਨਹੀਂ ਵਿੱਚ ਦੱਸੋ।",
        ask_medicines="ਕੀ ਤੁਸੀਂ ਅੱਜ ਦੀਆਂ ਦਵਾਈਆਂ ਲੈ ਲਈਆਂ ਹਨ?",
        from_family="ਤੁਹਾਡੇ ਪਰਿਵਾਰ ਵੱਲੋਂ ਇੱਕ ਸਵਾਲ ਹੈ।",
        ask_meal="ਅੱਜ ਤੁਸੀਂ ਕੀ ਖਾਧਾ?",
        ask_sleep="ਰਾਤ ਨੂੰ ਨੀਂਦ ਕਿਵੇਂ ਆਈ?",
        anything_else="ਹੋਰ ਕੁਝ ਦੱਸਣਾ ਹੈ?",
        call_back="ਮੈਂ ਥੋੜ੍ਹੀ ਦੇਰ ਬਾਅਦ ਫਿਰ call ਕਰਾਂਗੀ।",
        days=("ਅੱਜ", "ਕੱਲ੍ਹ", "ਪਰਸੋਂ"),
        parts=("ਸਵੇਰੇ", "ਦੁਪਹਿਰ", "ਰਾਤ", "ਸੌਣ ਵੇਲੇ"),
        yes=("ਹਾਂ", "ਹਾਂ ਜੀ", "ਲੈ ਲਈ", "ਹਾਂ ਲੈ ਲਈ"),
        no=("ਨਹੀਂ", "ਨਹੀਂ ਲਈ", "ਭੁੱਲ ਗਈ", "ਭੁੱਲ ਗਿਆ", "ਨਹੀਂ ਭੁੱਲ ਗਈ", "ਹਾਲੇ ਨਹੀਂ"),
        bye=("ਫੋਨ ਰੱਖਦੀ", "ਫੋਨ ਰੱਖਦਾ", "ਬਾਏ"),
        greeting=("ਸਤ ਸ੍ਰੀ ਅਕਾਲ",),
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
        ask_doctor="ଏ ବିଷୟରେ ମୁଁ ପରାମର୍ଶ ଦେଇପାରିବି ନାହିଁ। ଆପଣଙ୍କ doctor କିମ୍ବା pharmacist-ଙ୍କୁ ପଚାରି ନିଅନ୍ତୁ।",
        cannot_say="କ୍ଷମା କରିବେ, ସେ କଥା ମୁଁ କହିପାରିବି ନାହିଁ।",
        thanks="ଜଣାଇଥିବାରୁ ଧନ୍ୟବାଦ।",
        emergency="ଦେହ ବହୁତ ଖରାପ ଲାଗୁଥିଲେ ଏବେ 112 କୁ call କରନ୍ତୁ, କିମ୍ବା ଘରେ କାହାକୁ ଡାକନ୍ତୁ।",
        ask_dose="{name}, {when}। ଏହି ଔଷଧ ଆପଣ ଖାଇଛନ୍ତି କି?",
        yes_or_no="କେବଳ ହଁ କିମ୍ବା ନା କୁହନ୍ତୁ।",
        ask_medicines="ଆଜିର ଔଷଧ ଆପଣ ଖାଇଛନ୍ତି କି?",
        from_family="ଆପଣଙ୍କ ପରିବାର ତରଫରୁ ଗୋଟିଏ ପ୍ରଶ୍ନ ଅଛି।",
        ask_meal="ଆଜି କଣ ଖାଇଲେ?",
        ask_sleep="ରାତିରେ ନିଦ କେମିତି ହେଲା?",
        anything_else="ଆଉ କିଛି କହିବାର ଅଛି କି?",
        call_back="ମୁଁ ଟିକିଏ ପରେ ପୁଣି call କରିବି।",
        days=("ଆଜି", "ଗତକାଲି", "ପଅରଦିନ"),
        parts=("ସକାଳେ", "ଦିପହରେ", "ରାତିରେ", "ଶୋଇବା ବେଳେ"),
        yes=("ହଁ", "ଖାଇଛି", "ହଁ ଖାଇଛି", "ହଁ ନେଇଛି"),
        no=("ନା", "ଖାଇନି", "ନାହିଁ ଖାଇନି", "ଭୁଲିଗଲି", "ନାହିଁ", "ଏପର୍ଯ୍ୟନ୍ତ ନାହିଁ"),
        bye=("ଫୋନ ରଖୁଛି", "ବାଏ", "ବିଦାୟ"),
        greeting=("ନମସ୍କାର",),
    ),
}


# The referral as earlier calls said it, before `ask_doctor` took its place. It told the parent to
# take the others as they were told, so nothing says it now. A transcript may still hold it, and
# what follows one is read as talk of a dose that was missed.
RETIRED_REFERRALS = {
    "hi-IN": "छूटी हुई दवा के बारे में अपने doctor या pharmacist से पूछ लीजिए, और बाकी दवाएँ वैसे ही लेते रहिए जैसे उन्होंने बताया है।",
    "bn-IN": "যে ওষুধটা বাদ গেছে, সেটার কথা আপনার doctor বা pharmacist-কে জিজ্ঞেস করে নিন, আর বাকি ওষুধ ওঁরা যেমন বলেছেন তেমনই খাবেন।",
    "ta-IN": "விடுபட்ட மாத்திரை பற்றி உங்கள் doctor அல்லது pharmacist-கிட்ட கேளுங்கள், மற்ற மாத்திரைகளை அவங்க சொன்னபடி எடுத்துக் கொள்ளுங்கள்.",
    "te-IN": "తప్పిపోయిన మందు గురించి మీ doctor లేదా pharmacist ని అడగండి, మిగతా మందులు వారు చెప్పినట్టే వేసుకోండి.",
    "mr-IN": "राहिलेल्या गोळीबद्दल तुमच्या doctor किंवा pharmacist ला विचारा, आणि बाकीची औषधं त्यांनी सांगितल्याप्रमाणे घ्या.",
    "gu-IN": "જે દવા રહી ગઈ છે તેના વિશે તમારા doctor કે pharmacist ને પૂછી લો, અને બાકીની દવાઓ તેમણે કહ્યું છે તેમ લેતા રહેજો.",
    "kn-IN": "ತಪ್ಪಿದ ಮಾತ್ರೆಯ ಬಗ್ಗೆ ನಿಮ್ಮ doctor ಅಥವಾ pharmacist ಅವರನ್ನು ಕೇಳಿ, ಉಳಿದ ಮಾತ್ರೆಗಳನ್ನು ಅವರು ಹೇಳಿದ ಹಾಗೆಯೇ ತೆಗೆದುಕೊಳ್ಳಿ.",
    "ml-IN": "വിട്ടുപോയ ഗുളികയെക്കുറിച്ച് നിങ്ങളുടെ doctor-നോടോ pharmacist-നോടോ ചോദിക്കൂ, ബാക്കി മരുന്നുകൾ അവർ പറഞ്ഞതുപോലെ തന്നെ കഴിക്കൂ.",
    "pa-IN": "ਜਿਹੜੀ ਦਵਾਈ ਰਹਿ ਗਈ ਹੈ, ਉਸ ਬਾਰੇ ਆਪਣੇ doctor ਜਾਂ pharmacist ਤੋਂ ਪੁੱਛ ਲਓ, ਅਤੇ ਬਾਕੀ ਦਵਾਈਆਂ ਉਵੇਂ ਹੀ ਲੈਂਦੇ ਰਹੋ ਜਿਵੇਂ ਉਨ੍ਹਾਂ ਨੇ ਦੱਸਿਆ ਹੈ।",
    "od-IN": "ଛାଡ଼ି ଯାଇଥିବା ଔଷଧ ବିଷୟରେ ଆପଣଙ୍କ doctor କିମ୍ବା pharmacist-ଙ୍କୁ ପଚାରି ନିଅନ୍ତୁ, ଆଉ ବାକି ଔଷଧ ସେମାନେ ଯେମିତି କହିଛନ୍ତି ସେମିତି ଖାଆନ୍ତୁ।",
}


def for_parent(parent: dict) -> Spoken:
    """The wording for this parent's call."""
    return SPOKEN[languages.call_language(parent.get("language"))]
