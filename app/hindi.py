"""Hindi typed or spoken in Devanagari, turned into the Latin words the rest of the code knows."""
import re
import unicodedata

_WORDS = {
    # allergens
    "मूंगफली": "mungfali", "मूँगफली": "mungfali", "दूध": "doodh", "पनीर": "paneer", "दही": "dahi", "घी": "ghee",
    "मक्खन": "butter", "अंडा": "anda", "अंडे": "anda", "अण्डा": "anda", "अण्डे": "anda", "काजू": "kaju", "बादाम": "badam",
    "अखरोट": "walnut", "पिस्ता": "pista", "गेहूं": "wheat", "गेहूँ": "wheat", "मैदा": "maida", "सूजी": "sooji",
    "सोया": "soya", "झींगा": "jhinga", "झींगे": "jhinga", "केकड़ा": "crab", "मछली": "fish", "तिल": "sesame", "सरसों": "mustard",
    "अंडों": "anda", "एग": "egg", "एग्स": "eggs", "डेयरी": "dairy", "ग्लूटेन": "gluten", "सीफूड": "seafood",
    "मेवा": "dry fruit", "मेवे": "dry fruit", "मेवों": "dry fruit", "नट": "nut", "बटर": "butter", "क्रीम": "cream", "प्रॉन्स": "prawns", "आटा": "atta", "आटे": "atta",
    "खाने": "khane", "नट्स": "nuts", "पीनट": "peanut", "पीनट्स": "peanuts", "प्रॉन": "prawn", "मिल्क": "milk",
    "एलर्जी": "allergy", "ऐलर्जी": "allergy", "एलर्जिक": "allergic",
    # limits and grammar
    "और": "aur", "या": "ya", "नहीं": "nahi", "नही": "nahi", "बिना": "bina", "मत": "mat", "के": "ke", "से": "se", "में": "mein",
    "कम": "kam", "तक": "tak", "अंदर": "andar", "नीचे": "neeche", "रुपये": "rupaye", "रुपए": "rupaye", "रुपया": "rupaye",
    "मिनट": "min", "घंटा": "ghante", "घंटे": "ghante", "आधा": "aadhe", "आधे": "aadhe", "है": "hai", "मुझे": "mujhe", "कोई": "koi",
    "की": "ki", "का": "ka", "भी": "bhi", "कुछ": "kuch", "चाहिए": "chahiye", "क्या": "kya", "मैं": "main", "प्लीज": "please",
    "प्लीज़": "please", "प्लेट": "plate", "दे": "de", "हो": "ho", "गया": "gaya", "गई": "gayi", "खाना": "khana", "सिर्फ": "sirf", "वेज": "veg", "नॉनवेज": "nonveg",
    "जैन": "jain", "शाकाहारी": "shakahari", "तीखा": "teekha", "तीखी": "teekha", "मीठा": "meetha",
    "एक": "ek", "दो": "do", "तीन": "teen", "चार": "char",
    # consent
    "हाँ": "haan", "हां": "haan", "जी": "ji", "ठीक": "theek", "कर": "kar", "करो": "karo", "ऑर्डर": "order", "कन्फर्म": "confirm",
    "कैंसल": "cancel", "कैंसिल": "cancel", "रद्द": "cancel", "न": "na", "ना": "na",
    "क्यों": "kyon", "हुआ": "hua", "हुई": "hui",
    # common dishes, for basic mode
    "बिरयानी": "biryani", "डोसा": "dosa", "चिकन": "chicken", "इडली": "idli", "समोसा": "samosa",
    "मसाला": "masala", "चावल": "rice", "गुलाब": "gulab", "जामुन": "jamun", "चाट": "chaat", "मटन": "mutton", "वड़ा": "vada",
    "कॉफी": "coffee", "कॉफ़ी": "coffee", "चाय": "chai", "जूस": "juice", "लस्सी": "lassi", "शरबत": "sharbat", "पानी": "pani", "पुरी": "puri", "पूरी": "puri",
    "पीने": "peene", "पीना": "peena", "ड्रिंक": "drink", "ड्रिंक्स": "drinks", "शेक": "shake", "सोडा": "soda",
    "पाव": "pav", "भाजी": "bhaji", "रसमलाई": "rasmalai", "ब्राउनी": "brownie", "थाली": "thali", "खिचड़ी": "khichdi", "नूडल्स": "noodles", "पराठा": "paratha",
    "भेल": "bhel", "दाल": "dal", "दाबेली": "dabeli", "रोल": "roll", "छोले": "chole", "भटूरे": "bhature", "उपमा": "upma", "राजमा": "rajma",
    # often asked for, sold nowhere here
    "पिज्जा": "pizza", "पिज़्ज़ा": "pizza", "पिज़्ज़ा": "pizza", "पिज़्ज़ा": "pizza", "बर्गर": "burger", "पास्ता": "pasta", "सैंडविच": "sandwich", "मोमो": "momo", "मोमोज": "momos",
    "मोमोज़": "momos", "मोमोस": "momos", "केक": "cake", "आइसक्रीम": "icecream", "कोक": "coke", "पेप्सी": "pepsi", "कोला": "cola", "छाछ": "chaas", "सूप": "soup",
    "सुशी": "sushi", "कुल्फी": "kulfi", "जलेबी": "jalebi", "कचौरी": "kachori",
    # "what else is there?"
    "ऑप्शन": "option", "ऑप्शंस": "options", "ऑप्शन्स": "options", "विकल्प": "options", "आईडिया": "idea", "आइडिया": "idea", "मेन्यू": "menu", "मेनू": "menu",
    "बता": "bata", "बताओ": "batao", "बताइए": "bataiye", "दिखा": "dikha", "दिखाओ": "dikhao", "मिलेगा": "milega", "मिलता": "milta",
    "मेरा": "mera", "मेरी": "meri", "मेरे": "mere", "मैंने": "maine", "पहला": "pehla", "पहली": "pehli",
    "दूसरा": "doosra", "दूसरी": "doosri", "तीसरा": "teesra", "तीसरी": "teesri", "अलावा": "alawa",
    "प्यास": "thirsty", "लगी": "hai", "मन": "mann", "यार": "yaar", "मिलेगी": "milegi", "हैं": "hain",
    "ज्यादा": "zyada", "ज़्यादा": "zyada", "ऊपर": "upar", "होना": "hona", "सौ": "sau", "हजार": "hazaar", "हज़ार": "hazaar", "पांच": "paanch", "पाँच": "paanch", "छह": "chhe",
    "सात": "saat", "आठ": "aath", "पचास": "pachas", "साढ़े": "saadhe", "साढ़े": "saadhe", "सवा": "sava", "पौने": "paune", "नौ": "nau", "भाई": "bhai", "बहन": "behen", "मेहमान": "mehmaan", "अच्छे": "acche", "अच्छा": "accha", "मीठे": "meethe", "मीठी": "meethi", "मिठाई": "mithai", "खाता": "khata", "खाती": "khati", "चलेंगे": "chalenge", "चलेगा": "chalega",
    # cuisines, and the words of every dish name (a test checks that none is missing)
    "साउथ": "south", "नॉर्थ": "north", "इंडियन": "indian", "इण्डियन": "indian", "चाइनीज": "chinese", "चाइनीज़": "chinese", "स्ट्रीट": "street", "फूड": "food", "फ़ूड": "food",
    "हेल्दी": "healthy", "सी फूड": "seafood", "सी फ़ूड": "seafood", "सी-फूड": "seafood", "सी-फ़ूड": "seafood", "डेजर्ट": "dessert", "डेज़र्ट": "dessert", "डेजर्ट्स": "desserts", "डेज़र्ट्स": "desserts", "दम": "dum", "हैदराबादी": "hyderabadi", "मैसूर": "mysore",
    "मेदु": "medu", "मेदू": "medu", "रवा": "rava", "लेमन": "lemon", "जीरा": "jeera", "राइस": "rice", "कढ़ाई": "kadai", "कड़ाही": "kadai", "कढ़ाही": "kadai", "मंचूरियन": "manchurian",
    "शेजवान": "schezwan", "फ्राइड": "fried", "फ्राई": "fry", "हक्का": "hakka", "काठी": "kathi", "कुंग": "kung", "पाओ": "pao", "ग्रिल्ड": "grilled", "बाउल": "bowl", "बोल": "bol",
    "क्विनोआ": "quinoa", "सलाद": "salad", "स्प्राउट्स": "sprouts", "अंकुरित": "sprouts", "कस्टर्ड": "custard", "फ्रूट": "fruit", "ड्राई": "dry", "चॉकलेट": "chocolate", "चिक्की": "chikki",
    "करी": "curry", "सांभर": "sambar", "सांबर": "sambar", "साम्भर": "sambar", "रोगन": "rogan", "जोश": "josh", "मखनी": "makhani", "चेट्टिनाड": "chettinad", "आलू": "aloo", "टिक्का": "tikka",
    "मिलेट": "millet", "बिरियानी": "biryani", "डोसे": "dosa", "पूड़ी": "puri", "वडा": "vada", "परांठा": "paratha", "पनीर": "paneer", "चिली": "chilli", "स्पाइसी": "spicy", "नॉन": "non",
    "सबसे": "sabse", "सस्ता": "sasta", "सस्ती": "sasti", "सस्ते": "saste", "पहले": "pehle", "वाला": "wala", "वाली": "wali", "वाले": "wale", "सिर्फ़": "sirf", "केवल": "sirf",
    "सा": "sa", "कौनसा": "kaunsa", "कौनसे": "kaunse", "दिखाइए": "dikhaiye", "दिखाइये": "dikhaiye", "दिखाना": "dikhana",
    "दोस्त": "dost", "लिए": "liye", "लिये": "liye",
    "उपलब्ध": "available", "अवेलेबल": "available", "सुझाव": "suggestion", "कौन": "kaun",
}
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# \b is unreliable next to Devanagari vowel signs, so say "not inside a Devanagari word" directly.
_KNOWN = re.compile(r"(?<![\u0900-\u097F])(?:" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")(?![\u0900-\u097F])")


def to_latin(text: str) -> str:
    text = _KNOWN.sub(lambda m: _WORDS[m.group()], text.translate(_DIGITS)).replace("।", ".")
    return re.sub(r"\bsea[ -]food\b", "seafood", text)


_CONSONANTS = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहळ", (
    "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h l").split()))
_DOTTED = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "dh", "फ": "f"}
_VOWELS = dict(zip("अआइईउऊऋएऐऑओऔऍ", "a aa i ee u oo ri e ai o o au e".split()))
_SIGNS = dict(zip("ािीुूृेैॉोौॅ", "aa i ee u oo ri e ai o o au e".split()))


_USUAL = {"हैं": "hain", "मैंने": "maine", "ऑर्डर": "order", "लिए": "liye", "कहें": "kahen", "रेस्टोरेंट": "restaurant", "फ्रेश": "fresh", "करें": "karen", "हाँ": "haan"}


def _spell(word: str) -> str:
    """One Devanagari word in the English letters people type: "लेकिन" -> "lekin"."""
    word = unicodedata.normalize("NFD", word)  # splits "ज़" into its letter and its dot
    units: list[list[str]] = []  # [consonants, vowel]; the vowel "?" is the unwritten a
    i = 0
    while i < len(word):
        c, dot = word[i], word[i + 1:i + 2] == "\u093C"
        if c in _CONSONANTS:
            sound = _DOTTED.get(c, _CONSONANTS[c]) if dot else _CONSONANTS[c]
            i += dot
            if units and units[-1][1] == "+":
                units[-1] = [units[-1][0] + sound, "?"]
            else:
                units.append([sound, "?"])
        elif c in _SIGNS and units:
            units[-1][1] = _SIGNS[c]
        elif c == "\u094D" and units:  # joins two consonants
            units[-1][1] = "+"
        elif c in _VOWELS:
            units.append(["", _VOWELS[c]])
        elif c in "ँं":
            units.append(["n", ""])
        elif c == "ः":
            units.append(["h", ""])
        i += 1
    spoken = [k for k, (_, vowel) in enumerate(units) if vowel != ""]
    for at, k in enumerate(spoken):
        if units[k][1] in "?+":
            last, after = at == len(spoken) - 1, units[spoken[at + 1]] if at + 1 < len(spoken) else None
            silent = last and k == len(units) - 1 and at > 0 or (  # raam(a), chaah(a)ta
                after and 0 < at and after[1] not in "?+" and after[0] and units[spoken[at - 1]][1] and k + 1 == spoken[at + 1])
            units[k][1] = "" if silent or units[k][1] == "+" else "a"
    out = "".join(a + b for a, b in units)
    return re.sub(r"aa$", "a", re.sub(r"ee$", "i", out))


def romanise(text: str) -> str:
    """Hindi in English letters, for people who write Hinglish."""
    text = re.sub(r"[\u0900-\u0963\u0970-\u097F]+", lambda m: _USUAL.get(m.group()) or _WORDS.get(m.group()) or _spell(m.group()), text.translate(_DIGITS))
    return text.replace("।", ".")


def has_devanagari(text: str) -> bool:
    return re.search(r"[\u0900-\u097F]", text) is not None
