"""Hindi typed or spoken in Devanagari, turned into the Latin words the rest of the code knows."""
import re

_WORDS = {
    # allergens
    "मूंगफली": "mungfali", "मूँगफली": "mungfali", "दूध": "doodh", "पनीर": "paneer", "दही": "dahi", "घी": "ghee",
    "मक्खन": "butter", "अंडा": "anda", "अंडे": "anda", "अण्डा": "anda", "अण्डे": "anda", "काजू": "kaju", "बादाम": "badam",
    "अखरोट": "walnut", "पिस्ता": "pista", "गेहूं": "wheat", "गेहूँ": "wheat", "मैदा": "maida", "सूजी": "sooji",
    "सोया": "soya", "झींगा": "jhinga", "झींगे": "jhinga", "केकड़ा": "crab", "मछली": "fish", "तिल": "sesame", "सरसों": "mustard",
    "एलर्जी": "allergy", "एलर्जिक": "allergic",
    # limits and grammar
    "और": "aur", "या": "ya", "नहीं": "nahi", "नही": "nahi", "बिना": "bina", "मत": "mat", "के": "ke", "से": "se", "में": "mein",
    "कम": "kam", "तक": "tak", "अंदर": "andar", "नीचे": "neeche", "रुपये": "rupaye", "रुपए": "rupaye", "रुपया": "rupaye",
    "मिनट": "min", "घंटा": "ghante", "घंटे": "ghante", "आधा": "aadhe", "आधे": "aadhe", "है": "hai", "मुझे": "mujhe",
    "जैन": "jain", "शाकाहारी": "shakahari", "तीखा": "teekha", "तीखी": "teekha", "मीठा": "meetha",
    "एक": "ek", "दो": "do", "तीन": "teen", "चार": "char",
    # consent
    "हाँ": "haan", "हां": "haan", "जी": "ji", "ठीक": "theek", "कर": "kar", "करो": "karo", "ऑर्डर": "order", "कन्फर्म": "confirm",
    # common dishes, for basic mode
    "बिरयानी": "biryani", "डोसा": "dosa", "चिकन": "chicken", "इडली": "idli", "समोसा": "samosa",
}
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# \b is unreliable next to Devanagari vowel signs, so say "not inside a Devanagari word" directly.
_KNOWN = re.compile(r"(?<![\u0900-\u097F])(?:" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")(?![\u0900-\u097F])")


def to_latin(text: str) -> str:
    return _KNOWN.sub(lambda m: _WORDS[m.group()], text.translate(_DIGITS)).replace("।", ".")


def has_devanagari(text: str) -> bool:
    return re.search(r"[\u0900-\u097F]", text) is not None
