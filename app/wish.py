"""Reads the hard limits out of a message with plain code, before any model sees it.

"kuch spicy under 300, 30 min mein, no peanuts" -> at most Rs 300, 30 minutes, no peanut.
What is read here is pinned to the order (contract.py), so a model cannot forget it.
When every free model is out of quota, this is also what basic mode runs on.

When a phrase is ambiguous, an allergy is pinned (a wrong one is a nuisance, a missed one is
dangerous) and a price or time is not (the user would be stuck with a limit they never set).
"""
import re
from dataclasses import dataclass, field

from .catalog import catalog
from .guard import ALLERGENS, _SYNONYMS, lookup_allergen
from .hindi import has_devanagari, to_latin

# ---------------------------------------------------------------- price and time

_CURRENCY = r"(?:rs\.?|inr|₹|rupees?|rupaye|bucks)"
_NUM = r"(\d{1,3}(?:,\d{2})*,\d{3}(?!\d)|\d++(?:\.\d++)?+)(?:\s*(k|thousand|hazaa?r)\b)?+"
_NOT_MONEY = (r"(?!\s*-?\s*(?:min|hour|hr|ghant|km|star|people|person|log\b|plate|k?cal|roti|piece|item|dish|spice|gram|ml\b"
              r"|am\b|pm\b|o'?clock))")
_MONEY = re.compile(
    rf"(?:\b(?:under|below|within|less than|cheaper than|up\s?to|max(?:imum)?|(?:not|no) more than|at most|"
    rf"budget(?:\s+is|\s+of)?|limit(?:\s+is|\s+to|\s+of)?|raise\b[^.,;]{{0,30}}?\bto)|<=?)\s*({_CURRENCY}?)\s*{_NUM}{_NOT_MONEY}"
    rf"|({_CURRENCY}?)\s*\b{_NUM}\s*({_CURRENCY}?)\s*(?:ke\s+|se\s+)?(?:andar|under|neeche|niche|kam|tak|max|or less)\b")
_NOT_A_PRICE = re.compile(r"(?:\bnot|\bspice|\brat(?:ing|ed)|\bstars?|\blevel)(?:\s+(?:is|of|level))?\s*$")
_ARRIVING = re.compile(r"\b(?:deliver\w*|arriv\w*|reach\w*|here|ready|come|comes|home)(?:\s+it)?\s*$")

_TIME_WORDS = [(r"\b(?:one|an|1) (?:and a half hours?|hour and a half)\b|\bdedh ghant[ae]\b", "90 min"),
               (r"\bhalf an hour\b|\ba(?:a)?dh[ae] ghant[ae]\b", "30 min"), (r"\b(?:an|one|ek) (hour|ghant[ae])\b", r"1 \1")]
_TIME = re.compile(r"\b(\d{1,3}(?:\.\d{1,2})?)\s*-?\s*(?:hours?|hrs?|ghant[ae])\b(?:\s*(?:and|aur)?\s*(\d{1,2})\s*min)?"
                   r"|\b(\d{1,3})\s*-?\s*min(?:ute|at)?s?\b")
_PAST = re.compile(r"\b(?:ago|pehle|took|taken|waited|waiting|last (?:time|order)|yesterday)\b")
_AT_LEAST = re.compile(r"(?:\bafter|\bat ?least|\bover|\babove|(?<!not )(?<!no )\bmore than)\s*$")


def _price(t: str) -> tuple[int | None, int | None]:
    """The last price limit said ("under 300, no wait, under 500"), and any "deliver within 40"."""
    price = minutes = None
    for m in _MONEY.finditer(t):
        before = t[:m.start()]
        number, thousand = (m[2], m[3]) if m[2] else (m[5], m[6])
        value = int(float(number.replace(",", "")) * (1000 if thousand else 1))
        currency = m[1] or m[4] or m[7]
        if _NOT_A_PRICE.search(before):
            continue
        if not currency and not thousand and _ARRIVING.search(before):
            minutes = value
        elif value >= 30 or (currency and value):  # "max 2 rotis" is not Rs 2
            price = value
    return price, minutes


def _minutes(t: str) -> int | None:
    for pattern, digits in _TIME_WORDS:
        t = re.sub(pattern, digits, t)
    for clause in re.split(r"[,;!?]|\.(?!\d)|\bbut\b", t):
        if _PAST.search(clause):
            continue
        for m in _TIME.finditer(clause):
            if not _AT_LEAST.search(clause[:m.start()]):
                return int(m[3]) if m[3] else int(float(m[1]) * 60) + int(m[2] or 0) or None
    return None


# ---------------------------------------------------------------- allergies

def _any(words) -> str:
    """Longest first and atomic, so a long message can never make the search explode."""
    return "(?>(?:" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + r")(?:es|s)?\b)"


# After "no" or "without", only words that name an allergen: "no paneer" is a taste, "no peanuts" may not be.
_PLAIN = _any([a.replace("_", " ") for a in ALLERGENS] + [
    "groundnut", "moongphali", "mungfali", "nut", "treenut", "cashew", "kaju", "almond", "badam", "walnut", "pista", "milk",
    "doodh", "lactose", "anda", "ande", "soya", "wheat", "maida", "shell fish", "seafood", "prawn", "shrimp", "crab", "jhinga"])
# After the word "allergy", anything that contains one counts.
_FULL = _any([a.replace("_", " ") for a in ALLERGENS] + list(_SYNONYMS))
_SEP = r"(?:\s*(?:,|&|/|\+|\b(?:or|and|aur|ya|no|nor)\b))++\s*"
_AVOID = [re.compile(p) for p in (
    rf"\b(?:no|without|avoid|minus|bina|exclude|(?:can'?t|cannot|don'?t|dont|do not|never) (?:eat|have|take|want|put|add|use))"
    rf"\s+(?:any\s+)?({_PLAIN}(?:{_SEP}{_PLAIN})*+)",
    rf"\b({_PLAIN}(?:{_SEP}{_PLAIN})*+)[\s-]*(?:free|nahi|nahin|mat|ke bina)\b",
    rf"\b({_FULL}(?:{_SEP}{_FULL})*+)[\s-]*(?:se\s+)?(?:al+erg(?:y|ies|ic)|intoleran(?:t|ce))\b")]
_DENIED = re.compile(  # "no allergies", "not allergic to nuts"
    rf"\b(?:no longer|not|no|never|don'?t have|do not have)\s+(?:any |an? )?(?:(?:food|known|{_FULL}) ){{0,2}}al+erg\w*"
    rf"(?:\s+to\s+(?:any\s+)?{_FULL}(?:{_SEP}{_FULL})*+)?")
_ALLERGY = re.compile(r"\b(?:al+erg(?:ic|y|ies)|intoleran(?:t|ce)(?=\s+(?:to|of)\b))\b(\s*:|\s+(?:to|of|is|are|include)\b)?")
_LEAD = re.compile(r"^[\s:=\-]*+(?:(?:to|of|is|are|include|both|all|any|some|the|hai|hain|and|also|from)\b[\s:]*+)*+")
_ODD_ALLERGENS = {"fish", "sesame", "til", "mustard", "mushroom", "coconut", "corn", "celery", "kiwi", "strawberry", "banana",
                  "mango", "tomato", "garlic", "onion", "msg", "chickpea", "lentil", "besan", "sulphite", "sulfite"}
_NOT_ALLERGENS = set("""my an any no the have food severe your with and or a i is so because of this that it bad mild some known
    every mujhe mera meri mere usko koi bad serious what which has had mention mentioned se to anything something everything many few other""".split())


def _dish_words() -> set[str]:
    words = {w for d in catalog().dishes.values() for w in re.findall(r"[a-z]+", d.name.lower())}
    return words | {"roll", "shake", "sandwich", "pizza", "burger", "pasta", "noodles", "cake"}


def _starts_with_allergen(words: list[str]) -> int:
    """How many leading words name an allergen; 0 if the phrase is a dish ("butter chicken")."""
    size = next((n for n in (3, 2, 1) if len(words) >= n and lookup_allergen(" ".join(words[:n]))), 0)
    if not size and words and words[0].removesuffix("s") in _ODD_ALLERGENS:
        size = 1
    return 0 if len(words) > size and words[size] in _dish_words() else size


def _allergies(t: str) -> set[str]:
    t = _DENIED.sub(" ", t)
    found: set[str] = set()
    for pattern in _AVOID:
        for m in pattern.finditer(t):
            found.update(re.split(_SEP, m[1]))
    if re.search(r"\beggless\b", t):
        found.add("egg")
    for m in re.finditer(r"\b([a-z]{3,})\s+(?:se\s+)?allerg(?:y|ic)\b", t):  # "sesame allergy"
        if m[1] not in _NOT_ALLERGENS and not lookup_allergen(m[1]) and (m[1] in _ODD_ALLERGENS or m[1] not in _dish_words()):
            if re.match(r"\s*(?:$|[.,;!?]|please|hai|hoon|and|aur|so)", t[m.end():]) and "allergy" in m[0]:
                found.add(m[1])
    for m in list(_ALLERGY.finditer(t))[:8]:
        rest = re.split(r"[.;!?\n]|\bbut\b", t[m.end():])[0]
        for i, part in enumerate(p for p in re.split(_SEP, _LEAD.sub("", rest.lstrip(" ,"))) if p.strip()):
            words = _LEAD.sub("", part).split()
            if size := _starts_with_allergen(words):
                found.add(" ".join(words[:size]))
            elif i == 0 and m[1] and words and words[0] not in _NOT_ALLERGENS:  # "allergic to X": never drop an X we do not know
                found.add(words[0])
            else:
                break  # the list has ended: "allergic to peanuts, chicken biryani please"
    return found - {"i", "it", "that", "this", "my", "anything", "nothing", "none", "no", ""}


# ---------------------------------------------------------------- everything else

_MEAT = r"\b(?:chicken|mutton|fish|prawn|crab|rogan|non[\s-]?veg|egg|anda|murg)"
_NOT = r"(?<!not )(?<!not a )(?<!no )(?<!non )(?<!non-)(?<!isn't )(?<!aren't )(?<!without )(?<!remove )(?<!nor )"
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ek": 1, "do": 2, "teen": 3, "char": 4}
_QTY = r"\d{1,2}|" + "|".join(w for w in _NUMBER_WORDS if w != "do") + r"|do(?!\s+(?:you|u|i|we|they|not|it)\b)"


@dataclass
class Wish:
    max_total: int | None = None
    max_eta_minutes: int | None = None
    diet: str | None = None
    allergens: list[str] = field(default_factory=list)
    min_spice: int | None = None
    max_spice: int | None = None
    quantity: int | None = None

    def clauses(self) -> dict:
        """The part that gets pinned to the order. Spice and quantity are taste, not limits."""
        return {k: v for k, v in (("max_total", self.max_total), ("max_eta_minutes", self.max_eta_minutes),
                                  ("diet", self.diet), ("allergens", self.allergens)) if v}


def _clean(text: str) -> str:
    return " ".join(to_latin(text.lower().replace("’", "'")).split())


def read(text: str) -> Wish:
    t = _clean(text)
    wish = Wish()
    wish.max_total, arriving = _price(t)
    wish.max_eta_minutes = _minutes(t) or arriving
    allergens = _allergies(t)

    liked = t
    for pattern in _AVOID:  # "vegetarian, no eggs" does not ask for eggs
        liked = pattern.sub(" ", liked)
    if not re.search(_MEAT, liked):  # "one vegetarian thali and a chicken biryani" must not ban the chicken
        if re.search(rf"{_NOT}\bjain\b", t):
            wish.diet = "jain"
        elif re.search(rf"{_NOT}\b(?:vegetarian|pure veg|shakahari|vegan|(?:i am|i'm|im) (?:a )?veg)\b", t):
            wish.diet = "veg"
        if re.search(rf"{_NOT}\bvegan\b", t):
            allergens |= {"dairy", "egg"}
    wish.allergens = sorted(allergens)

    if re.search(r"\b(?:less|not (?:too |so |very )?|non|kam|no)[\s-]*(?:spicy|spice|teekha|mirchi)\b|\bmild\b", t):
        wish.max_spice = 2
    elif re.search(r"\b(?:spicy|teekha|tikha|chatpata|mirchi)\b", t):
        wish.min_spice = 3

    if m := (re.search(rf"\b(?:make (?:it|that)|for|x)\s*({_QTY})\b{_NOT_MONEY}", t)
             or re.search(rf"^(?:please )?(?:order|get(?: me)?|i want|add|send)?\s*({_QTY})\s+(?!min|rs|rupee|do\b)[a-z]", t)
             or re.search(rf"\b({_QTY})\s*(?:kar do|plates?|log(?:on)?)\b", t)):
        wish.quantity = _NUMBER_WORDS.get(m[1]) or int(m[1]) or None
    return wish


_YES = _any("""yes yep yeah yup yess y sure ok okay confirm confirmed approve approved proceed haan han ha ji kardo""".split() + [
    "go ahead", "go for it", "do it", "place it", "place the order", "place order", "place my order", "order it", "order kar do",
    "order karo", "theek hai", "thik hai", "kar do", "confirm it", "confirm karo", "confirm kar do", "confirm order",
    "confirm the order", "book it"])
_POLITE = _any(["please", "pls", "plz", "thanks", "thank you", "bhai", "sir", "ji"])


def is_yes(text: str) -> bool:
    """A plain yes and nothing else. "Yes but make it two" is a change, not consent."""
    if "?" in text:
        return False
    t = re.sub(r"[^\w\s]", " ", _clean(text))
    return re.fullmatch(rf"\s*+(?:(?:{_YES}|{_POLITE})\s*+)++", t) is not None \
        and re.fullmatch(rf"\s*+(?:{_POLITE}\s*+)++", t) is None


def names_the_order(text: str) -> bool:
    """Does this sentence speak about placing the order (or raising its limit)?"""
    return re.search(r"\b(?:order|place|confirm|book|raise|approve|go ahead)", _clean(text)) is not None


_HINGLISH = re.compile(r"\b(?:kuch|hai|hain|nahi|nahin|mujhe|chahiye|karo|kardo|kar do|andar|aur|bhai|wala|wali|teekha|kya|koi|haan|"
                       r"dena|batao|mangwa\w*|khana|accha|achha|bhi|yaar|hoon|kitna|kahan|jaldi|meetha|karna)\b")


def language(text: str, earlier: str = "") -> str:
    """Which language to answer in. A prompt rule alone did not hold (see evals), so code decides."""
    if has_devanagari(text):
        return "Hindi in Devanagari script"
    if _HINGLISH.search(text.lower()):
        return "Hinglish"
    if earlier and len(text.split()) <= 2:  # "300" or "dosa" says nothing: keep the language of the chat
        return language(earlier)
    return "English"
