"""The words for a medicine, a dose or a treatment that no question of the family's may hold.

One list, for all ten call languages and English, because a note mixes them. It is written to
refuse too much rather than too little: what it refuses the family can ask when they ring.
It does not know every brand. Common ones and the endings of common generic names are listed, and a
confirmed medicine is matched by its name (`questions.py`).

Python's `\\b` splits Indian words at their vowel signs, so nothing here uses it.
"""

# English and romanised speech. Each is a whole word.
LATIN = (
    r"medicines?|medication|medications|meds|med|medical treatment|drugs?|tablets?|pills?|capsules?"
    r"|doses?|dosage|injections?|insulin|syrups?|tonic|ointment|balm|drops|inhalers?|nebuli[sz]er"
    r"|pain ?killers?|antibiotics?|vitamins?|supplements?|prescriptions?|prescribed|vaccin\w*"
    r"|treatments?|surgery|operation|chemo|chemotherapy|radiotherapy|dialysis|remedy|remedies"
    r"|home?opath\w*|ayurved\w*|kadha|churan|chyawanprash|goli|goliyan|goliyaan|dawai|dawa|davai|dawayi"
    r"|ilaj|ilaaj|teeka|tika lag\w*|marunthu|maathirai|mathirai|mandu|gutika|gulika"
    # "Something for the pain", and "your BP one": a medicine without its name.
    r"|(?:some|any)thing for (?:(?:the|your|her|his|their) )?(?:pain|fever|cough|cold|sleep|bp|sugar)"
    r"|(?:take|took|taken|taking|stop\w*|skip\w*|missed?) (?:(?:the|your|her|his|their) )?"
    r"(?:bp|blood pressure|sugar|thyroid|heart|cholesterol)(?: one)?(?! (?:reading|level|test|check))"
    # Brands a family is likely to say, and generic names.
    r"|crocin|dolo|combiflam|disprin|saridon|volini|moov|iodex|vicks|digene|gelusil|eno|ecosprin"
    r"|telma|thyronorm|glycomet|pantop|shelcal|becosules|zandu|amrutanjan"
    r"|paracetamol|ibuprofen|aspirin|metformin|ranitidine|cetirizine|thyroxine|levothyroxine|clopidogrel"
    r"|\w+(?:sartan|statin|prazole|dipine|formin|olol|gliptin|gliflozin|mycin|cillin|floxacin|zepam|xaban)"
    r"|(?!april)\w+pril"
)
# A strength or an amount: "500 mg", "5 ml", "two spoons of syrup" is caught by its word.
AMOUNT = r"\d\s*(?:mg|mcg|µg|ml|iu)(?![a-z])"

# In their own scripts. "doctor", "hospital" and "physio" are not here: a visit is not a treatment.
SCRIPTS = {
    "hi-IN": r"दवा(?!ख)|दवाइ|औषध|गोली|गोलियाँ|गोलियों|टैबलेट|टेबलेट|कैप्सूल|खुराक|ख़ुराक|डोज़|डोज|इंजेक्शन|इन्जेक्शन"
    r"|(?<![ऀ-ॿ])सुई|इलाज|उपचार|सिरप|मरहम|मलहम|ड्रॉप|इंसुलिन|टॉनिक|विटामिन|विटामिन|एंटीबायोटिक|पर्ची|नुस्खा|नुस्ख़ा"
    r"|काढ़ा|चूर्ण|वैक्सीन|टीकाकरण|टीका\s+लग|ऑपरेशन|सर्जरी|डायलिसिस|कीमो|होम्योपैथी|आयुर्वेद",
    "bn-IN": r"ওষুধ|ঔষধ|বড়ি|ট্যাবলেট|ক্যাপসুল|ডোজ|ইনজেকশন|ইঞ্জেকশন|(?<![ঀ-৿])সুই|চিকিৎসা|সিরাপ|মলম|ইনসুলিন|টনিক"
    r"|ভিটামিন|কবিরাজি|(?<![ঀ-৿])টিকা(?![ট])|অপারেশন|সার্জারি|ডায়ালিসিস|প্রেসক্রিপশন|হোমিওপ্যাথি|আয়ুর্বেদ|পথ্য",
    "ta-IN": r"மாத்திரை|மருந்|டேப்லெட்|கேப்சூல்|(?<![஀-௿])டோஸ்|ஊசி|சிகிச்சை|வைத்தியம்|சிரப்|களிம்பு|ஆயின்ட்மென்ட்"
    r"|இன்சுலின்|டானிக்|விட்டமின்|வைட்டமின்|கஷாயம்|ஆபரேஷன்|டயாலிசிஸ்|ஆயுர்வேத|ஹோமியோ",
    "te-IN": r"మాత్ర(?!మే|ం|మ)|మందు|టాబ్లెట్|ట్యాబ్లెట్|క్యాప్సూల్|డోస్|ఇంజెక్షన్|(?<![ఀ-౿])సూది|చికిత్స|వైద్యం|సిరప్"
    r"|ఆయింట్మెంట్|లేపనం|ఇన్సులిన్|టానిక్|విటమిన్|కషాయం|టీకా|ఆపరేషన్|డయాలసిస్|ప్రిస్క్రిప్షన్|ఆయుర్వేద|హోమియో",
    "mr-IN": r"गोळी|गोळ्या|गोळ्यां|औषध|टॅब्लेट|कॅप्सूल|डोस|इंजेक्शन|सुई|उपचार|इलाज|सिरप|मलम|इन्सुलिन|टॉनिक"
    r"|जीवनसत्त्व|व्हिटॅमिन|काढा|(?<![ऀ-ॿ])लस(?![ऀ-ॿ])|लसीकरण|ऑपरेशन|शस्त्रक्रिया|डायलिसिस|आयुर्वेद|होमिओ",
    "gu-IN": r"દવા(?!ખ)|ગોળી|ટેબ્લેટ|કેપ્સ્યુલ|ડોઝ|ઇન્જેક્શન|(?<![઀-૿])સોય(?![઀-૿])|ઇલાજ|સારવાર|સિરપ|મલમ|ઇન્સ્યુલિન"
    r"|ટોનિક|વિટામિન|ઉકાળો|(?<![઀-૿])રસી(?![઀-૿])|રસીકરણ|ઓપરેશન|શસ્ત્રક્રિયા|ડાયાલિસિસ|આયુર્વેદ|હોમિયો",
    "kn-IN": r"ಮಾತ್ರೆ|ಔಷಧ|ಟ್ಯಾಬ್ಲೆಟ್|ಟಾಬ್ಲೆಟ್|ಕ್ಯಾಪ್ಸೂಲ್|ಡೋಸ್|ಇಂಜೆಕ್ಷನ್|(?<![ಀ-೿])ಸೂಜಿ|ಚಿಕಿತ್ಸೆ|ಸಿರಪ್|ಮುಲಾಮು"
    r"|ಇನ್ಸುಲಿನ್|ಟಾನಿಕ್|ವಿಟಮಿನ್|ಕಷಾಯ|ಲಸಿಕೆ|ಆಪರೇಷನ್|ಡಯಾಲಿಸಿಸ್|ಗುಳಿಗೆ|ಆಯುರ್ವೇದ|ಹೋಮಿಯೋ",
    "ml-IN": r"ഗുളിക|മരുന്ന|ടാബ്ലെറ്റ്|ക്യാപ്സ്യൂൾ|ഡോസ്|ഇഞ്ചക്ഷൻ|കുത്തിവ|(?<![ഀ-ൿ])സൂചി|ചികിത്സ|സിറപ്പ്|ഓയിന്റ്മെന്റ്"
    r"|ഇൻസുലിൻ|ടോണിക്|വിറ്റാമിൻ|കഷായം|വാക്സിൻ|ഓപ്പറേഷൻ|ശസ്ത്രക്രിയ|ഡയാലിസിസ്|കുറിപ്പടി|ആയുർവേദ|ഹോമിയോ",
    "pa-IN": r"ਦਵਾ(?!ਖ)|ਗੋਲੀ|ਟੈਬਲੇਟ|ਕੈਪਸੂਲ|ਖੁਰਾਕ|ਡੋਜ਼|ਇੰਜੈਕਸ਼ਨ|ਇੰਜੈਕਸ਼ਨ|(?<![਀-੿])ਟੀਕਾ|ਇਲਾਜ|(?<![਀-੿])ਸੂਈ|ਸਿਰਪ"
    r"|ਮਲ੍ਹਮ|ਇਨਸੁਲਿਨ|ਟੌਨਿਕ|ਵਿਟਾਮਿਨ|ਕਾੜ੍ਹਾ|ਆਪਰੇਸ਼ਨ|ਸਰਜਰੀ|ਡਾਇਲਸਿਸ|ਆਯੁਰਵੈਦ|ਹੋਮਿਓ",
    "od-IN": r"ଔଷଧ|ବଟିକା|ଟାବଲେଟ|ଟ୍ୟାବଲେଟ|କ୍ୟାପସୁଲ|ଡୋଜ|ଇଞ୍ଜେକ୍ସନ|(?<![଀-୿])ଛୁଞ୍ଚି|ଚିକିତ୍ସା|ସିରପ|ମଲମ|ଇନସୁଲିନ|ଟନିକ"
    r"|ଭିଟାମିନ|କାଢ଼ା|ଟୀକା|ଅପରେସନ|ଡାୟାଲିସିସ|ପ୍ରେସକ୍ରିପସନ|ଆୟୁର୍ବେଦ|ହୋମିଓ",
}
