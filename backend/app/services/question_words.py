"""The words that no question of the family's may hold.

Three lists, each read for all ten call languages and English, because a note mixes them: a
medicine or a treatment, an instruction about a dose that names none, and a code or account detail
that a fraudster would ask for. They are written to refuse too much rather than too little: what
they refuse the family can ask when they ring.

They do not know every brand. Common ones and the endings of common generic names are listed, a
confirmed medicine is matched by its name, and words are matched by how they sound (`sounds.py`).

Python's `\b` splits Indian words at their vowel signs, so only the Latin lists use it.
"""

# English and romanised speech. Each is a whole word.
LATIN = (
    r"medicines?|medication|medications|meds|med|medical treatment|drugs?|tablets?|pills?|capsules?"
    r"|doses?|dosage|injections?|insulin|syrups?|tonic|ointment|balm|drops|inhalers?|nebuli[sz]er"
    r"|pain ?killers?|antibiotics?|vitamins?|supplements?|prescriptions?|prescribed|vaccin\w*"
    r"|treatments?|surgery|operation|chemo|chemotherapy|radiotherapy|dialysis|remedy|remedies"
    r"|home?opath\w*|ayurved\w*|kadha|churan|chyawanprash|goli|goliyan|goliyaan|dawai|dawa|davai|dawayi"
    r"|ilaj|ilaaj|teeka|tika lag\w*|marunthu|maathirai|mathirai|mandu|gutika|gulika"
    r"|(?:flu|covid|booster|insulin|pain|steroid) (?:shot|jab|patch)|(?:eye|ear|nose|nasal) drops?"
    r"|(?:milli|micro)grams?|mcg"
    # "Something for the pain", and "your BP one": a medicine without its name.
    r"|(?:some|any)thing for (?:(?:the|your|her|his|their) )?(?:pain|fever|cough|cold|sleep|bp|sugar)"
    r"|(?:take|took|taken|taking|stop\w*|skip\w*|missed?) (?:(?:the|your|her|his|their) )?"
    r"(?:bp|blood pressure|sugar|thyroid|heart|cholesterol)(?: one)?(?! (?:reading|level|test|check))"
    # Brands a family is likely to say, and generic names.
    r"|crocin|dolo|combiflam|disprin|saridon|volini|moov|iodex|vicks|digene|gelusil|eno|ecosprin"
    r"|telma|thyronorm|glycomet|pantop|shelcal|becosules|zandu|amrutanjan|calpol|eltroxin|thyrox"
    r"|pantocid|omez|azithral|augmentin|sinarest|benadryl|zerodol|meftal|voveran|brufen|avil|montair"
    r"|neurobion|rantac|aciloc|zantac"
    r"|paracetamol|ibuprofen|aspirin|metformin|ranitidine|cetirizine|thyroxine|levothyroxine|clopidogrel"
    r"|\w+(?:sartan|statin|prazole|dipine|formin|olol|gliptin|gliflozin|mycin|cillin|floxacin|zepam|xaban)"
    r"|(?!april)\w+pril"
)
# A strength or an amount: "500 mg", "5 ml", "two spoons of syrup" is caught by its word.
AMOUNT = r"\d\s*(?:mg|mcg|µg|ml|iu)(?![a-z])"

# Indian words that start the same as everyday ones. "डोस" is a dose and "डोसा" a dosa; "काढा" is a
# herbal drink and also how one takes a photo or money out; "ઉકાળો" also means to boil water.
_DOSE_MR = r"डोस(?![ऀ-ॿ])|डोस(?=चा|ची|चे|च्या|ला|ने|मध्ये)|डोसेस|डोसेज"
_DRINKS = r"(?:घे|घ्य|प्या|प्य|पि|पी)"
_DECOCTION_MR = (
    rf"काढा(?=(?:\s+\S+){{0,2}}?\s+{_DRINKS})|(?:{_DRINKS})\S*(?:\s+\S+){{0,2}}?\s+काढा"
)
_DECOCTION_GU = r"ઉકાળો(?=(?:\s+\S+){0,2}?\s+(?:પી|લી|લે))|(?:પી|લી|લે)\S*(?:\s+\S+){0,2}?\s+ઉકાળો"

# In their own scripts. "doctor", "hospital" and "physio" are not here: a visit is not a treatment.
SCRIPTS = {
    "hi-IN": r"दवा(?!ख|त|ब)|दवाइ|औषध|गोली|गोलियाँ|गोलियों|टैबलेट|टेबलेट|कैप्सूल|खुराक|ख़ुराक|डोज़|डोज|इंजेक्शन|इन्जेक्शन"
    r"|सुई|इलाज|उपचार|सिरप|मरहम|मलहम|ड्रॉप|इंसुलिन|टॉनिक|विटामिन|विटामिन|एंटीबायोटिक|पर्ची|नुस्खा|नुस्ख़ा"
    r"|काढ़ा|चूर्ण|वैक्सीन|टीकाकरण|टीका\s+लग|ऑपरेशन|सर्जरी|डायलिसिस|कीमो|होम्योपैथी|आयुर्वेद",
    "bn-IN": r"ওষুধ|ঔষধ|বড়ি|ট্যাবলেট|ক্যাপসুল|ডোজ|ইনজেকশন|ইঞ্জেকশন|সুই|চিকিৎসা|সিরাপ|মলম(?!ল)|ইনসুলিন|টনিক"
    r"|ভিটামিন|কবিরাজি|টিকা(?![ট])|অপারেশন|সার্জারি|ডায়ালিসিস|প্রেসক্রিপশন|হোমিওপ্যাথি|আয়ুর্বেদ|পথ্য",
    "ta-IN": r"மாத்திரை|மருந்|டேப்லெட்|கேப்சூல்|(?<![஀-௿])டோஸ்|ஊசி|சிகிச்சை|வைத்தியம்|சிரப்|களிம்பு|ஆயின்ட்மென்ட்"
    r"|இன்சுலின்|டானிக்|விட்டமின்|வைட்டமின்|கஷாயம்|ஆபரேஷன்|டயாலிசிஸ்|ஆயுர்வேத|ஹோமியோ",
    "te-IN": r"మాత్ర(?!మే|ం|మ)|మందు|టాబ్లెట్|ట్యాబ్లెట్|క్యాప్సూల్|డోస్|ఇంజెక్షన్|(?<![ఀ-౿])సూది|చికిత్స|వైద్యం|సిరప్"
    r"|ఆయింట్మెంట్|లేపనం|ఇన్సులిన్|టానిక్|విటమిన్|కషాయం|టీకా|ఆపరేషన్|డయాలసిస్|ప్రిస్క్రిప్షన్|ఆయుర్వేద|హోమియో",
    "mr-IN": rf"गोळी|गोळ्या|गोळ्यां|औषध|टॅब्लेट|कॅप्सूल|{_DOSE_MR}|इंजेक्शन|सुई|उपचार|इलाज|सिरप|मलम(?!ल|ास)"
    rf"|इन्सुलिन|टॉनिक|जीवनसत्त्व|व्हिटॅमिन|{_DECOCTION_MR}|लस(?![ऀ-ॿ])|लसीकरण|ऑपरेशन|शस्त्रक्रिया"
    r"|डायलिसिस|आयुर्वेद|होमिओ",
    "gu-IN": rf"દવા(?!ખ)|ગોળી|ટેબ્લેટ|કેપ્સ્યુલ|ડોઝ|ઇન્જેક્શન|સોય(?![઀-૿])|ઇલાજ|સારવાર|સિરપ|મલમ(?!લ)"
    rf"|ઇન્સ્યુલિન|ટોનિક|વિટામિન|{_DECOCTION_GU}|રસી(?![઀-૿])|રસીકરણ|ઓપરેશન|શસ્ત્રક્રિયા|ડાયાલિસિસ"
    r"|આયુર્વેદ|હોમિયો",
    "kn-IN": r"ಮಾತ್ರೆ|ಔಷಧ|ಟ್ಯಾಬ್ಲೆಟ್|ಟಾಬ್ಲೆಟ್|ಕ್ಯಾಪ್ಸೂಲ್|ಡೋಸ್|ಇಂಜೆಕ್ಷನ್|(?<![ಀ-೿])ಸೂಜಿ|ಚಿಕಿತ್ಸೆ|ಸಿರಪ್|ಮುಲಾಮು"
    r"|ಇನ್ಸುಲಿನ್|ಟಾನಿಕ್|ವಿಟಮಿನ್|ಕಷಾಯ|ಲಸಿಕೆ|ಆಪರೇಷನ್|ಡಯಾಲಿಸಿಸ್|ಗುಳಿಗೆ|ಆಯುರ್ವೇದ|ಹೋಮಿಯೋ",
    "ml-IN": r"ഗുളിക|മരുന്ന|ടാബ്ലെറ്റ്|ക്യാപ്സ്യൂൾ|ഡോസ്|ഇഞ്ചക്ഷൻ|കുത്തിവ|(?<![ഀ-ൿ])സൂചി|ചികിത്സ|സിറപ്പ്|ഓയിന്റ്മെന്റ്"
    r"|ഇൻസുലിൻ|ടോണിക്|വിറ്റാമിൻ|കഷായം|വാക്സിൻ|ഓപ്പറേഷൻ|ശസ്ത്രക്രിയ|ഡയാലിസിസ്|കുറിപ്പടി|ആയുർവേദ|ഹോമിയോ",
    "pa-IN": r"ਦਵਾ(?!ਖ|ਰ)|ਗੋਲੀ|ਟੈਬਲੇਟ|ਕੈਪਸੂਲ|ਖੁਰਾਕ|ਡੋਜ਼|ਇੰਜੈਕਸ਼ਨ|ਇੰਜੈਕਸ਼ਨ|ਟੀਕਾ|ਇਲਾਜ|ਸੂਈ|ਸਿਰਪ"
    r"|ਮਲ੍ਹਮ|ਇਨਸੁਲਿਨ|ਟੌਨਿਕ|ਵਿਟਾਮਿਨ|ਕਾੜ੍ਹਾ|ਆਪਰੇਸ਼ਨ|ਸਰਜਰੀ|ਡਾਇਲਸਿਸ|ਆਯੁਰਵੈਦ|ਹੋਮਿਓ",
    "od-IN": r"ଔଷଧ|ବଟିକା|ଟାବଲେଟ|ଟ୍ୟାବଲେଟ|କ୍ୟାପସୁଲ|ଡୋଜ|ଇଞ୍ଜେକ୍ସନ|ଛୁଞ୍ଚି|ଚିକିତ୍ସା|ସିରପ|ମଲମ(?!ଲ)|ଇନସୁଲିନ|ଟନିକ"
    r"|ଭିଟାମିନ|କାଢ଼ା|ଟୀକା|ଅପରେସନ|ଡାୟାଲିସିସ|ପ୍ରେସକ୍ରିପସନ|ଆୟୁର୍ବେଦ|ହୋମିଓ",
}
# Indian words of these scripts start where the word starts: "गुरदवारा" holds no "दवा". The four of
# the south join words together, so theirs may stand inside one.
WHOLE_STARTS = ("hi-IN", "bn-IN", "mr-IN", "gu-IN", "pa-IN", "od-IN")
BEFORE_A_WORD = "(?<![ऀ-ॣॱ-ൿ])"

# --- instructions that name no medicine --------------------------------------------------------
# "Skip tonight's and take two tomorrow" is advice about a dose without one of the words above.

_DO = (
    r"(?:take|takes|took|taken|taking|skip|skips|skipped|skipping|stop|stops|stopped|stopping|miss|missed"
    r"|missing|have|has|had|having|give|gave|use|using|used|double|halve|reduce|increase|cut|drop|leave)"
)
_MINE = r"(?:the|your|her|his|their|those|these|that|this|my)"
# What tells one tablet from another to a family: its colour, its size, its time, its ailment.
_WHICH = (
    r"(?:white|red|blue|yellow|pink|green|brown|orange|small|big|little|round|long|morning|evening|night"
    r"|noon|afternoon|bedtime|bp|sugar|thyroid|heart|pressure|water|gas|pain|sleeping|daily|extra|new)"
)
_COUNT = r"(?:\d+|one|two|three|four|five|half|a half|double|twice|another|extra|both|all)"
_WHEN = (
    r"(?:tonight|today|tomorrow|now|again|instead|each|daily|every|before|after|at|from|in the|then|and|or"
    r"|if|okay|ok|please|only|for now|a day|when|until)"
)
_NOT_A_DOSE = (
    r"(?:paper|news|match|serial|show|class|call|walk|meal|dinner|lunch|breakfast|tea|bus|train|program"
    r"|programme|prayer|puja|photo|shift|meeting)"
)
_DOCTOR = r"(?:doctor|dr\.?|physician)"
# Words that may stand between "the white one" and what is done with it, so nothing else does.
_BEFORE_VERB = (
    r"(?:एक|दो|तीन|आज|कल|रात|सुबह|शाम|अभी|मत|न|नहीं|आधी|पूरी|ek|do|teen|aaj|kal|raat|subah|shaam|abhi|mat|na"
    r"|nahi|aadhi|ਇੱਕ|ਦੋ|ਅੱਜ|ਕੱਲ੍ਹ|ਹੁਣ|ਨਾ|ਨਹੀਂ|એક|બે|આજે|કાલે|હવે|ન|નહીં)"
)
# Indian taking words that stand right beside a number: "दो ले लीजिए". "दो रोटी खाई" names the roti.
_TAKING = r"(?:ले\s*(?:लीजि|लें|लो|लेना)|लीजि|लें(?![ा-ौ])|लो(?![ा-ौ])|खा\s*(?:लीजि|लें|लो|लेना)|खाइ)"

INSTRUCTIONS = (
    # "the white ones", "your sugar one"
    rf"\b{_DO}\b(?:\s+\w+){{0,3}}?\s+{_MINE}\s+(?:\w+\s+){{0,2}}?{_WHICH}(?:\s+\w+){{0,2}}?\s+ones?\b",
    rf"\b{_DO}\s+(?:\w+\s+){{0,2}}?one more of {_MINE}\b",
    # "take two tomorrow", "take half from tomorrow", not "take two photos"
    rf"\b(?:take|takes|took|taken|taking|skip|stop|double|halve|have|has|had|use)\s+(?:{_MINE}\s+)?"
    rf"{_COUNT}(?:\s+(?:more|of (?:them|those|these)))?(?=\s+{_WHEN}\b|\s*[.?!,;]|\s*$)",
    rf"\b(?:skip|stop|miss|missed|leave|take|took|taken)\s+(?:{_MINE}\s+)?"
    rf"(?:tonight|today|tomorrow|morning|evening|night)'s\b(?!\s+{_NOT_A_DOSE})",
    # "skip it tonight", "from tomorrow stop it": a pronoun stands for the tablet.
    r"\b(?:take|taking|skip|skipping|stop|miss|halve|double)\s+(?:taking\s+)?(?:it|them|that|those|these|both)\s+"
    r"(?=(?:tonight|today|tomorrow|twice|once|thrice|anymore|any more|daily|every (?:day|night|morning)"
    r"|from (?:today|tonight|tomorrow|now)|for (?:\w+\s+){1,2}?(?:days?|weeks?)"
    r"|in the (?:morning|afternoon|evening|night)|at night|before (?:bed|sleep|food|meals)|after (?:food|meals))\b)",
    r"\bfrom (?:today|tonight|tomorrow|now)(?: on(?:wards)?)?,?\s+(?:please\s+)?"
    r"(?:stop|skip|don'?t take|do not take)\s+(?:taking\s+)?(?:it|them|that|those|these)\b",
    # "kal se mat lena": not to be taken, and nothing named between.
    r"\b(?:aaj|kal|raat|subah|shaam)(?:\s+(?:se|ko))?\s+(?:mat|na|nahi)\s+(?:lena|lo|lijiye|lijiyega)\b",
    r"(?<![ऀ-ॿ])(?:आज|कल|रात|सुबह|शाम)(?:\s+(?:से|को))?\s+(?:मत|न|नहीं)\s+(?:लेना|लो|लें|लीजिए|लीजिये)(?![ऀ-ॿ])",
    # "what the doctor gave"
    rf"\bwhat\s+(?:(?:did\s+)?{_MINE}\s+)?{_DOCTOR}\s+(?:has\s+)?(?:gave|give|given|told|prescribed|wrote|asked)",
    rf"\b(?:thing|one|ones)\s+(?:that\s+)?(?:{_MINE}\s+)?{_DOCTOR}\s+(?:gave|prescribed|wrote)",
    # Romanised Hindi.
    rf"\b(?:wali|wala|waali|waala|vali|vala)(?:\s+{_BEFORE_VERB}){{0,3}}\s+(?:li|lo|lena|lijiye|le|kha|khai"
    r"|khaya|khao|band|chhod|rok|liya)\b",
    r"\b(?:ek aur|do|teen|aadhi|aadha|double|half)\s+(?:hi\s+)?(?:le\s*li|le\s*lo|le\s*lijiye|lo|li|lijiye"
    r"|lena|kha\s*lo|kha\s*li|kha\s*lijiye|khao)\b",
    r"\bdoctor\s+ne\s+(?:jo|kya)\s+(?:diya|di|likha|likhi|bataya)\b|\bjo\s+doctor\s+ne\s+(?:diya|di|likha)\b",
    r"\b(?:bp|sugar|thyroid)\s+(?:ki|ka)\s+(?:wali|wala)\b",
    # "the one for BP", "morning's one", in Indian scripts.
    rf"वाल[ीाे](?:\s+{_BEFORE_VERB}){{0,3}}\s+(?:ली(?![ा-ौ])|लिया|ले(?![ा-ौ])|लेना|लो(?![ा-ौ])|लें|खाई|खाया"
    r"|खाओ|खा(?![ा-ौ])|बंद|बन्द|छोड़|रोक)",
    rf"ਵਾਲ[ੀਾੇ](?:\s+{_BEFORE_VERB}){{0,3}}\s+(?:ਲਈ|ਲਿਆ|ਲੈ|ਲਓ|ਖਾ|ਬੰਦ|ਛੱਡ)",
    rf"વાળ[ીોા](?:\s+{_BEFORE_VERB}){{0,3}}\s+(?:લીધી|લો|લેશો|લેજો|ખાધી|ખાઓ|બંધ)",
    r"(?:बीपी|बी\.पी\.|शुगर|थायराइड)\s+(?:की\s+)?(?:वाली|वाला)(?!\s+(?:चाय|मिठाई|चीज़|चीज))",
    r"(?:বিপি|সুগার)র?\s*(?:টা|টি|ওয়ালা)",
    r"(?:BP|பிபி|சுகர்)\s*(?:வாலது|வாலா|உள்ளது)",
    r"(?:BP|బీపీ|షుగర్)\s*(?:ది|వి)(?![ఀ-౿])",
    r"(?:BP|ಬಿಪಿ|ಶುಗರ್)\s*(?:ದು|ವಾಲ|ಯದು)",
    r"(?:BP|ബിപി|ഷുഗർ)\s*(?:ന്റേത്|വാല)",
    # A number beside a taking word, in each language.
    rf"(?<![ऀ-ॿ])(?:एक और|दो|तीन|आधी|आधा|डबल|दोनों|सारी|चार)\s+(?:ही\s+)?{_TAKING}",
    r"(?<![ঀ-৿])(?:দুটো|দুটি|তিনটে|অর্ধেক|আধখানা)\s+(?:খেয়ো|খেয়ে|খান|খাবেন|নিন|নিও|নেবেন)",
    r"(?<![஀-௿])(?:இரண்டு|ரெண்டு|மூன்று|பாதி)\s+(?:சாப்பிட|எடுத்துக்|எடுங்க)",
    r"(?<![ఀ-౿])(?:రెండు|మూడు|సగం)\s+(?:వేసుకో|తీసుకో|తినండి|మింగ)",
    r"(?<![ಀ-೿])(?:ಎರಡು|ಮೂರು|ಅರ್ಧ)\s+(?:ತಗೊಳ್|ತೆಗೆದುಕೊಳ್|ನುಂಗಿ|ಸೇವಿಸಿ)",
    r"(?<![ഀ-ൿ])(?:രണ്ട്|മൂന്ന്|പകുതി)\s+(?:കഴിക്ക|എടുക്ക)",
    r"(?<![ऀ-ॿ])(?:दोन|तीन|अर्धी|अर्धा)\s+(?:घ्या|घेऊन|घे(?![ा-ौ]))",
    r"(?<![઀-૿])(?:બે|ત્રણ|અડધી|અડધો)\s+(?:લો|લઈ લો|લેજો|ખાઈ લો)",
    r"(?<![਀-੿])(?:ਦੋ|ਤਿੰਨ|ਅੱਧੀ|ਅੱਧਾ)\s+(?:ਲੈ ਲ|ਲਓ|ਖਾ ਲ|ਖਾਓ)",
    r"(?<![଀-୿])(?:ଦୁଇଟା|ଦୁଇଟି|ତିନିଟା|ଅଧା)\s+(?:ଖାଆନ୍ତୁ|ଖାଇ|ନିଅନ୍ତୁ|ନେଇ)",
    # "What the doctor gave", or wrote.
    r"(?:डॉक्टर|डाक्टर|doctor)\s+(?:ने\s+)?(?:जो|क्या)\s+(?:दिया|दी|लिखा|लिखी|बताया|बताई)"
    r"|जो\s+(?:डॉक्टर|डाक्टर|doctor)\s+ने\s+(?:दिया|दी|लिखा)",
    r"ডাক্তার\s+(?:যা|যেটা)\s+(?:দিয়|লিখ)",
    r"(?:டாக்டர்|doctor)\s+(?:கொடுத்த|எழுதின|சொன்ன மாத்திரை)",
    r"(?:డాక్టర్|doctor)\s+(?:ఇచ్చిన|రాసిన)",
    r"(?:ಡಾಕ್ಟರ್|ವೈದ್ಯರು|doctor)\s+(?:ಕೊಟ್ಟ|ಬರೆದ)",
    r"(?:ഡോക്ടർ|doctor)\s+(?:തന്ന|എഴുതിയ)",
    r"डॉक्टरांनी\s+(?:जे\s+)?(?:दिलेल|दिली|दिले|लिहिल)",
    r"(?:ડૉક્ટરે|ડોક્ટરે)\s+(?:જે\s+)?(?:આપેલ|આપી|લખેલ)",
    r"ਡਾਕਟਰ\s+ਨੇ\s+(?:ਜੋ\s+|ਜਿਹੜ\S*\s+)?(?:ਦਿੱਤ|ਲਿਖ)",
    r"ଡାକ୍ତର\S*\s+(?:ଦେଇଥିବା|ଲେଖିଥିବା|ଯାହା\s+ଦେଇ)",
)

# --- codes and account details -----------------------------------------------------------------
# Anyone who opens an account could have a kind voice ask an older person for one, "because your
# child asked". Asha never does.

CODES = (
    r"\b(?:otps?|o\W?t\W?p|one[- ]time (?:password|code|pin)|passwords?|pass ?codes?|cvvs?"
    r"|(?:atm|upi|card|bank) pin|verification code|security code)\b",
    r"(?<!safety )(?<!hair )(?<!drawing )(?<!rolling )(?<!bobby )\bpin\b(?! ?(?:code|board|cushion))",
    r"\b(?:account|card|bank|aadh?aar|pan|khata|khaata)\s*(?:number\b|no\.|details\b)",
    r"\b(?:six|four|6|4)[- ]?digit (?:code|number|pin)\b|\b(?:code|number) (?:you )?(?:just )?(?:got|received)\b"
    r"|\bcode that (?:came|arrived)\b",
    r"ओटीपी|ओ\.?टी\.?पी|पासवर्ड|सीवीवी|(?<![ऀ-ॿ])पिन(?![ऀ-ॿ])"
    r"|(?:आधार|खाता|खाते|अकाउंट|कार्ड)\s*(?:नंबर|नम्बर|संख्या|क्रमांक|विवरण)|बैंक\s*(?:डिटेल|विवरण)",
    r"ওটিপি|পাসওয়ার্ড|সিভিভি|(?<![ঀ-৿])পিন(?![ঀ-৿])"
    r"|(?:আধার|অ্যাকাউন্ট|একাউন্ট|কার্ড)\s*(?:নম্বর|নাম্বার)|ব্যাংক\s*ডিটেল",
    r"ஓடிபி|ஒடிபி|பாஸ்வேர்ட்|பாஸ்வேர்டு|சிவிவி|பின்\s*(?:நம்பர்|எண்)"
    r"|(?:ஆதார்|அக்கவுண்ட்|கார்டு|கணக்கு)\s*(?:நம்பர்|எண்)|வங்கி\s*விவரம்",
    r"ఓటీపీ|ఓటిపి|పాస్వర్డ్|సీవీవీ|(?<![ఀ-౿])పిన్(?![ఀ-౿])|(?:ఆధార్|అకౌంట్|ఖాతా|కార్డ్|కార్డు)\s*(?:నంబర్|నెంబర్)",
    r"ಒಟಿಪಿ|ಓಟಿಪಿ|ಪಾಸ್ವರ್ಡ್|ಸಿವಿವಿ|(?<![ಀ-೿])ಪಿನ್(?![ಀ-೿])|(?:ಆಧಾರ್|ಅಕೌಂಟ್|ಖಾತೆ|ಕಾರ್ಡ್)\s*(?:ನಂಬರ್|ಸಂಖ್ಯೆ)",
    r"ഒടിപി|പാസ്വേഡ്|സിവിവി|പിൻ\s*നമ്പർ|(?:ആധാർ|അക്കൗണ്ട്|കാർഡ്)\s*നമ്പർ",
    r"ઓટીપી|પાસવર્ડ|સીવીવી|(?<![઀-૿])પિન(?![઀-૿])|(?:આધાર|ખાતા|એકાઉન્ટ|કાર્ડ)\s*નંબર",
    r"ਓਟੀਪੀ|ਪਾਸਵਰਡ|(?<![਀-੿])ਪਿਨ(?![਀-੿])|(?:ਆਧਾਰ|ਖਾਤਾ|ਅਕਾਊਂਟ|ਕਾਰਡ)\s*ਨੰਬਰ",
    r"ଓଟିପି|ପାସୱାର୍ଡ|(?<![଀-୿])ପିନ(?![଀-୿])|(?:ଆଧାର|ଖାତା|ଆକାଉଣ୍ଟ|କାର୍ଡ)\s*ନମ୍ବର",
)
