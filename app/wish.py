"""Reads the hard limits out of a message with plain code, before any model sees it.

"kuch spicy under 300, 30 min mein, no peanuts" -> at most Rs 300, 30 minutes, no peanut.
What is read here is pinned to the order (contract.py), so a model cannot forget it.
When every free model is out of quota, this is also what basic mode runs on.
"""
import re
from dataclasses import dataclass, field

from .guard import ALLERGENS, read_allergens

_RS = r"(?:rs\.?|inr|₹|rupees|rupaye|bucks)?\s*"
_NUM = r"(\d[\d,]*)(?![\d,])"
_NOT_TIME = r"(?!\s*(?:-\s*)?(?:min|hour|hr|km|star|people|person|log|plate))"
_MONEY = [
    rf"(?:under|below|within|less than|cheaper than|up\s?to|max(?:imum)?|(?:not|no) more than|at most|"
    rf"budget(?:\s+is|\s+of)?|limit(?:\s+is|\s+to|\s+of)?|raise (?:it |the limit |my limit )?to|<=?)\s*{_RS}{_NUM}{_NOT_TIME}",
    rf"{_RS}{_NUM}\s*{_RS}(?:ke\s+|se\s+)?(?:andar|under|neeche|niche|kam|tak|max|or less)\b",
]
_TIME = [
    (r"(\d+)\s*-?\s*(?:min(?:ute)?s?|minat)\b(?!\s*(?:ago|pehle))", 1),
    (r"\b(\d+)\s*(?:hours?|hrs?|ghante)\b(?!\s*(?:ago|pehle))", 60),
]
_TIME_WORDS = [(r"\bhalf an hour\b|\baadhe ghante\b", 30), (r"\b(?:an|one|ek) (?:hour|ghante)\b(?! ago)", 60)]

# In "no X", X must be something the data tracks: "no onions" is a taste, not an allergy.
_TRACKED = "|".join(sorted(
    [a.replace("_", " ") for a in ALLERGENS] +
    ["peanuts", "groundnuts?", "moongphali", "mungfali", "nuts?", "tree nuts?", "cashews?", "kaju", "almonds?", "badam",
     "milk", "lactose", "eggs?", "anda", "soya", "shell ?fish", "seafood", "prawns?", "shrimps?", "crab", "maida"],
    key=len, reverse=True))
_LIST = rf"((?:{_TRACKED})(?:(?:\s*,\s*|\s+(?:or|and|aur|ya|no)\s+|\s*&\s*)+(?:{_TRACKED}))*)\b"
_AVOID = [rf"\b(?:no|without|avoid|minus|bina|exclude|(?:can'?t|cannot|don'?t|do not) (?:eat|have|take))\s+(?:any\s+)?{_LIST}",
          rf"\b{_LIST}[\s-]*(?:free|nahi|nahin|mat|ke bina|se allergy|allergy|allergic)\b"]
_ALLERGIC = r"\b(?:allergic to|allergy (?:to|of|is)|allergies\s*:?)\s+([a-z ,&]+)"
_MEAT = r"\b(?:chicken|mutton|fish|prawn|crab|rogan|non[\s-]?veg|egg|anda|murg)"

_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ek": 1, "do": 2, "teen": 3, "char": 4}
_QTY = "|".join([r"\d{1,2}", *_NUMBER_WORDS])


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


def read(text: str) -> Wish:
    t = " ".join(text.lower().replace("’", "'").split())
    wish = Wish()
    for pattern in _MONEY:
        if m := re.search(pattern, t):
            wish.max_total = int(m.group(1).replace(",", "")) or None
            break
    for pattern, scale in _TIME:
        if m := re.search(pattern, t):
            wish.max_eta_minutes = int(m.group(1)) * scale or None
            break
    else:
        wish.max_eta_minutes = next((v for p, v in _TIME_WORDS if re.search(p, t)), None)

    avoid: set[str] = set()
    for pattern in _AVOID:
        for m in re.finditer(pattern, t):
            avoid |= set(re.split(r"\s*,\s*|\s+(?:or|and|aur|ya|no)\s+|\s*&\s*", m.group(1)))
    if (m := re.search(_ALLERGIC, t)) and not re.search(r"\b(?:not|no longer|never) allerg", t):
        for part in re.split(r"\s*,\s*|\s+(?:or|and|aur)\s+|\s*&\s*", m.group(1)):
            words = part.split()  # "peanuts please" -> try "peanuts please", then "peanuts"
            known = next((w for w in (" ".join(words[:n]) for n in (3, 2, 1)) if read_allergens([w])[0]), None)
            avoid.add(known or (words[0] if words else ""))
    wish.allergens = sorted(a for a in avoid if a and a not in ("i", "it", "that", "this", "the", "my", "anything"))

    liked = re.sub("|".join(_AVOID), " ", t)  # "vegetarian, no eggs" does not ask for eggs
    if not re.search(_MEAT, liked):  # "one vegetarian thali and a chicken biryani" must not ban the chicken
        if re.search(r"\bjain\b", t):
            wish.diet = "jain"
        elif re.search(r"\b(?:vegetarian|pure veg|shakahari|vegan|(?:i am|i'm|im) (?:a )?veg)\b", t):
            wish.diet = "veg"
        if "vegan" in t:
            wish.allergens = sorted({*wish.allergens, "dairy", "egg"})

    if re.search(r"\b(?:less|not (?:too |so |very )?|non|kam|no)[\s-]*(?:spicy|spice|teekha|mirchi)\b|\bmild\b", t):
        wish.max_spice = 2
    elif re.search(r"\b(?:spicy|teekha|tikha|chatpata|mirchi)\b", t):
        wish.min_spice = 3

    if m := (re.search(rf"\b(?:make (?:it|that)|for|x)\s*({_QTY})\b{_NOT_TIME}", t)
             or re.search(rf"^(?:please )?(?:order|get(?: me)?|i want|add|send)?\s*({_QTY})\s+(?!min|rs|rupee|do\b)[a-z]", t)
             or re.search(rf"\b({_QTY})\s*(?:kar do|plates?|log(?:on)?)\b", t)):
        wish.quantity = _NUMBER_WORDS.get(m.group(1)) or int(m.group(1)) or None
    return wish


_YES = r"yes|yep|yeah|yup|y|sure|ok|okay|confirm(?:ed)?|approved?|go ahead|do it|proceed|place (?:it|the order|order|my order)|" \
       r"order (?:it|kar ?do|karo)|haan|han|ji|theek hai|thik hai|kar ?do|confirm (?:it|karo|kar ?do)|book it"


def is_yes(text: str) -> bool:
    """A plain yes and nothing else. "Yes but make it two" is a change, not consent."""
    if "?" in text:
        return False
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return re.fullmatch(rf"\s*(?:(?:{_YES}|please|thanks|bhai)\s*)+", t) is not None \
        and re.fullmatch(r"\s*(?:(?:please|thanks|bhai|ji)\s*)+", t) is None
