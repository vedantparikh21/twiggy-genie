"""Hindi typed or spoken in Devanagari, turned into the Latin words the rest of the code knows."""
import re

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
    "कॉफी": "coffee",
}
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# \b is unreliable next to Devanagari vowel signs, so say "not inside a Devanagari word" directly.
_KNOWN = re.compile(r"(?<![\u0900-\u097F])(?:" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")(?![\u0900-\u097F])")


def to_latin(text: str) -> str:
    return _KNOWN.sub(lambda m: _WORDS[m.group()], text.translate(_DIGITS)).replace("।", ".")


def has_devanagari(text: str) -> bool:
    return re.search(r"[\u0900-\u097F]", text) is not None
