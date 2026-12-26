"""Reads the hard limits out of a message with plain code, before any model sees it.

"kuch spicy under 300, 30 min mein, no peanuts" -> at most Rs 300, 30 minutes, no peanut.
What is read here is pinned to the order (contract.py), so a model cannot forget it.
When every free model is out of quota, this is also what basic mode runs on.

When a phrase is ambiguous, an allergy is pinned (a wrong one is a nuisance, a missed one is
dangerous) and a price or time is not (the user would be stuck with a limit they never set).
"""
import functools
import re
from dataclasses import dataclass, field

from .catalog import catalog
from .guard import ALLERGENS, _SYNONYMS, lookup_allergen
from .hindi import has_devanagari, to_latin

# ---------------------------------------------------------------- price and time

_CURRENCY = r"(?:rs\.?|inr|₹|rupees?|rupaye|bucks)"
_NUM = r"(\d{1,3}(?:,\d{2})*,\d{3}(?!\d)|\d++(?:\.\d++)?+)(?:\s*(k|thousand|hazaa?r)\b)?+"
_NOT_MONEY = (r"(?!\s*-?\s*(?:min|hour|hr|ghant|km|star|people|person|log\b|plate|k?cal|roti|piece|item|dish|spice|gram|ml\b"
              r"|am\b|pm\b|o'?clock)|\s*(?:-|to)\s*\d{1,3}\s*-?\s*(?:min|hour|hr|ghant))")  # nor "30 to 40 min"
_A_PRICE_FOLLOWS = rf"\s*(?:{_CURRENCY}\s*|(?=[3-9]\d|\d{{3}}|\d{{1,2}},\d|\d[\d.]*\s*k\b))\d[\d,]*+(?:\.\d++)?+(?:\s*k\b)?{_NOT_MONEY}"
# "don't spend more than 300", "it should not cross 300": a limit said as something not to do
_NO = r"\b(?:(?!isn't|aren't|wasn't|didn't)\w+n't|dont|cant|wont|doesnt|shouldnt|mustnt|not|never|cannot|without)"  # and not the "nt" of "want"
_NOT_OVER = (rf"{_NO}\s+(?:(?:want|to|be|spend|spending|pay|paying|go|going|cost|costing|let|it|the|total|bill|price|get|give|anything|something|me|a|dish|order)\s+){{0,6}}"
             r"(?:more than|over|above|beyond|past|exceed(?:ing)?|cross(?:ing)?)|\bkeep (?:it|the total|the bill|the price|this) (?:to|at|around)|\b(?:only|just) (?:have|got|spend)")
_MONEY = re.compile(
    rf"(?:\b(?:under|below|within|less than|cheaper than|up\s?to|max(?:imum)?|(?:not|no) more than|at most|"
    rf"{_NOT_OVER}|"
    rf"(?:jeb|pocket|budget) bole|budget(?:\s+is|\s+of)?|limit(?:\s+is|\s+to|\s+of)?|raise\b[^.,;]{{0,30}}?\bto)|<=?)\s*({_CURRENCY}?)\s*{_NUM}{_NOT_MONEY}"
    rf"|({_CURRENCY}?)\s*\b{_NUM}\s*({_CURRENCY}?)\s*(?:ke\s+|se\s+)?(?:(?:andar|neeche|niche|kam|tak|or less|max(?:imum)? hai"
    rf"|(?:zyada|jyada|upar|oopar)\s+(?:ka\s+|ki\s+|kuch\s+)?(?:nahi|nahin|mat|na)|(?:ka|is my|is the) (?:budget|limit|max(?:imum)?))\b"
    rf"|(?:under|max|tops|at most)\b(?!{_A_PRICE_FOLLOWS}))")  # "for 4 under 1000": the 4 is not the price
_NOT_A_PRICE = re.compile(r"(?:\bnot|\bspice|\brat(?:ing|ed)|\bstars?|\blevel)(?:\s+(?:is|of|level))?\s*$")
_ARRIVING = re.compile(r"\b(?:deliver\w*|arriv\w*|reach\w*|here|ready|come|comes|home)(?:\s+it)?\s*$")

_TIME_WORDS = [(r"\b(?:one|an|1) (?:and a half hours?|hour and a half)\b|\bdedh ghant[ae]\b", "90 min"),
               (r"\bhalf an hour\b|\ba(?:a)?dh[ae] ghant[ae]\b", "30 min"), (r"\b(?:an|one|ek) (hour|ghant[ae])\b", r"1 \1")]
_TIME = re.compile(r"\b(\d{1,3}(?:\.\d{1,2})?)\s*-?\s*(?:hours?|hrs?|ghant[ae])\b(?:\s*(?:and|aur)?\s*(\d{1,2})\s*min)?"
                   r"|\b(\d{1,3})\s*-?\s*min(?:ute|at)?s?\b")
_NOT_A_LIMIT = re.compile(r"\b(?:ago|(?:min(?:ute)?s?|ghant[ae]|hours?) pehle|took|taken|taking|waited|waiting|last (?:time|order)|yesterday|why|too long|be home)\b")
_COMPLAINT = re.compile(r"\b(?:already|(?:it'?s|has|have) been|running late)\b(?!.*\b(?:in|within|under) \d)")
_CHANGES = re.compile(r"\b(?:raise|increase|extend|change|make it|up ?to|within|under|max|in|fine|ok|okay|then|allow|can wait|instead|tak|andar)\b")
_AT_MOST = re.compile(rf"{_NO}\s+(?:(?:take|takes|taking|be|cost|want|to|wait|waiting|make|me|us|it|that|this|the|food|order|delivery|dish|come|arrive|go|cross|let|any|should|much)\s+){{0,5}}(?:more than|over|above|longer than)\s*$")  # "should not take more than 30 minutes"
_AT_LEAST = re.compile(r"(?:\bafter|\bat ?least|\bover|\babove|(?<!not )(?<!no )\bmore than)\s*$")


_UNITS = {w: n for n, words in enumerate(("one a ek", "two do", "three teen", "four char chaar", "five paanch panch", "six chhe chhah", "seven saat", "eight aath", "nine nau"), 1)
          for w in words.split()}
_TENS = {w: n * 10 for n, words in enumerate(("ten", "twenty bees", "thirty tees", "forty chalis chaalis", "fifty pachas pachaas", "sixty", "seventy sattar", "eighty assi", "ninety nabbe"), 1)
         for w in words.split()}
_UNIT, _TEN = "|".join(_UNITS), "|".join(_TENS)
_NUMBER = re.compile(  # "three hundred and fifty", "ek hazaar paanch sau", "saadhe teen sau"
    rf"(?<!-)\b(?:(saadhe|sadhe|sava|paune) )?(?:({_TEN})[ -])?({_UNIT}) (hundred|sau|thousand|hazaa?r)\b"
    rf"(?:(?: and| aur)? ({_UNIT}) (?:hundred|sau)\b)?(?:(?: and| aur)? ({_TEN})\b(?!\s*-?\s*min)(?:[ -](one|two|three|four|five|six|seven|eight|nine)\b(?! hundred))?)?")


def _in_digits(t: str) -> str:
    """Amounts said in words. The whole amount is read or none of it: "ek hazaar paanch sau" is no limit of 500."""
    def value(m) -> str:
        part = {"saadhe": .5, "sadhe": .5, "sava": .25, "paune": -.25}.get(m[1], 0)
        size = 100 if m[4] in ("hundred", "sau") else 1000
        return str(int((_TENS.get(m[2], 0) + _UNITS[m[3]] + part) * size + 100 * _UNITS.get(m[5], 0) + _TENS.get(m[6], 0) + _UNITS.get(m[7], 0)))
    return _NUMBER.sub(value, t)


# "I only have 300" is a limit, "I just have 45 guests" is not: after these words the number must stand alone.
_STANDS_ALONE = re.compile(rf"\s*(?:$|{_CURRENCY}|[.,;!?]|(?:for (?!\d)|to spend|left|today|tonight|on me|with me|and|so|but|please|max|total)\b)")


def _price(t: str) -> tuple[int | None, int | None]:
    """The last price limit said ("under 300, no wait, under 500"), and any "deliver within 40"."""
    price = minutes = None
    for m in _MONEY.finditer(t):
        before = t[:m.start()]
        number, thousand = (m[2], m[3]) if m[2] else (m[5], m[6])
        value = int(float(number.replace(",", "")) * (1000 if thousand else 1))
        currency = m[1] or m[4] or m[7]
        if _NOT_A_PRICE.search(before) or not (currency or thousand or _STANDS_ALONE.match(t[m.end():])) and re.match(r"(?:keep|only|just) ", m[0]):
            continue
        if re.match(r"(?:keep|only|just) ", m[0]) and re.match(rf"\s*(?:{_CURRENCY})?\s*(?:off|cashback|cash back|coupon|discount|refund|back|extra|from)\b", t[m.end():]):
            continue  # "I just got Rs 100 cashback"
        if not currency and not thousand and (_ARRIVING.search(before) or m[5] and value <= 120 and re.search(r"\b(?:in|within)\s*$", before)):  # "in 40 tops"
            minutes = value
        elif value >= 30 or (currency and value):  # "max 2 rotis" is not Rs 2
            price = value
    return price, minutes


def _minutes(t: str) -> int | None:
    for pattern, digits in _TIME_WORDS:
        t = re.sub(pattern, digits, t)
    for clause in re.split(r"[,;!?]|\.(?!\d)|\bbut\b", t):
        if _NOT_A_LIMIT.search(clause) or _COMPLAINT.search(clause):
            continue
        for m in _TIME.finditer(clause):
            if _AT_MOST.search(clause[:m.start()]) or not _AT_LEAST.search(clause[:m.start()]):
                return int(m[3]) if m[3] else int(float(m[1]) * 60) + int(m[2] or 0) or None
    return None


# ---------------------------------------------------------------- allergies

def _any(words) -> str:
    """Longest first and atomic, so a long message can never make the search explode."""
    return "(?>(?:" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + r")(?:es|s)?\b)"


# After "no" or "without", only words that name an allergen: "no paneer" is a taste, "no peanuts" may not be.
_PLAIN = _any([a.replace("_", " ") for a in ALLERGENS] + [
    "groundnut", "moongphali", "mungfali", "nut", "treenut", "cashew", "kaju", "almond", "badam", "walnut", "pista", "milk",
    "doodh", "lactose", "anda", "ande", "soya", "wheat", "sesame", "til", "maida", "shell fish", "seafood", "prawn", "shrimp", "crab", "jhinga"])
# After the word "allergy", anything that contains one counts.
_FULL = _any([a.replace("_", " ") for a in ALLERGENS] + list(_SYNONYMS))
_SEP = r"(?:\s*(?:,|&|/|\+|\b(?:or|and|aur|ya|no|nor)\b))++\s*"
_NEVER = (r"\b(?:no|without|avoid(?:ing)?|minus|bina|hold|exclud(?:e|ing)|skip|leave out|nothing (?:with|containing|having|that (?:has|contains))|free (?:of|from)|(?:stay|keep) away from"
          r"|(?:can'?t|cannot|can not|don'?t|dont|do not|does ?n'?t|does not|never|should ?n'?t|should not|must ?n'?t|must not"
          r"|not able to|unable to|not) (?:(?:really|ever|usually|normally|actually|even) )?(?:eat|have|take|want|put|add|use|give me|include|contain|containing|tolerate|like|send))\s+")
_FILL = r"(?:(?:anything (?:with|containing|having|that (?:has|contains))|any|all|more|the|added|extra|of|kinds?|traces|eating|having|taking|using|even)\s+){0,4}+"
_LISTED = rf"({_PLAIN}(?:{_SEP}{_PLAIN})*+)"
_TASTE = r"(?:fish|meat|chicken|mutton|onions?|garlic|mushrooms?|paneer)"
_AVOID = [re.compile(p) for p in (
    rf"{_NEVER}{_FILL}(?:(?:{_TASTE}(?:\s*,\s*|\s+(?:or|and|nor)\s+)){{0,3}}{_TASTE}\s*,?\s+(?:or|and|nor)\s+)?+{_LISTED}",
    rf"\b{_LISTED}[\s-]*(?:(?:bilkul|allowed|kabhi|bhi)\s+)?(?:free|nahi|nahin|mat|ke bina)\b",
    rf"(?<!not )\b(?:sensitive|anaphylactic|reacts?(?: badly)?) to\s+{_FILL}{_LISTED}",
    rf"(?<!no )(?<!any )(?<!n't have a )(?<!not have a )\b(?:problems?|trouble|issues?) with\s+{_FILL}{_LISTED}",
    rf"\b{_LISTED}\s+(?:(?:is|are)\s+)?(?:not (?:allowed|ok|okay|fine)|off limits|a problem|(?:will|can|could) kill|kills?|upsets?)\b",
    rf"\b{_LISTED}\s+se\s+(?:problem|dikkat|pareshani)\b(?!\s+(?:nahi|nahin)\b)",
    rf"\b{_LISTED}\s+(?:makes?|gives?)\s+(?:me|my|us|him|her|them)\b",
    rf"\b({_FULL}(?:(?:{_SEP}|\s+){_FULL})*+)[\s-]*(?:(?:se|ki|ka|ke)\s+)?(?:al+erg(?:y|ies|ic)|intoleran(?:t|ce))\b")]
_ODD_ALLERGENS = {"fish", "sesame", "til", "mustard", "mushroom", "coconut", "corn", "celery", "kiwi", "strawberry", "banana",
                  "mango", "tomato", "garlic", "onion", "msg", "chickpea", "lentil", "besan", "sulphite", "sulfite", "chocolate"}
# Food on this menu that people can be allergic to, though the word alone is usually a wish.
_INGREDIENTS = {"chicken", "mutton", "meat", "rice", "paneer", "aloo", "potato", "gobi", "palak", "rajma", "dal"}
_NAMED = _any(_ODD_ALLERGENS | _INGREDIENTS)
_GOES_ON = set("so also too both bhi hai hoon i get can find show then severely".split())
_WISHES = set("want get me order need send give find some with plate plates one two ek do chahiye".split())
_DENIED = re.compile(  # "no allergies", "not allergic to nuts"
    r"\bal+erg(?:y|ies|ic)\s+(?:(?:bhi|to)\s+)?(?:nahi|nahin|none|nil)\b|"
    r"\b(?:no longer|not|no|zero|never(?: had| have)?|don'?t have|do not have|ha(?:ve|s)n'?t(?: got)?|(?:none of us|nobody|no one)(?: here| at home)? (?:has|have|is))"
    rf"\s+(?:any |an? )?(?:(?:food|known|{_FULL}|{_NAMED}) ){{0,2}}al+erg\w*"
    rf"(?:\s+to\s+(?:any\s+)?{_FULL}(?:{_SEP}{_FULL})*+)?")
_ALLERGY = re.compile(r"\b(?:al+erg(?:ic|y|ies)|intoleran(?:t|ce)(?=\s+(?:to|of)\b))\b(\s*:|\s+(?:to|of|is|are|include)\b)?")
_LEAD = re.compile(r"^[\s:=\-]*+(?:(?:to|of|is|are|include|both|all|any|some|the|hai|hain|and|also|from)\b[\s:]*+)*+")
_NOT_ALLERGENS = set("""my an any no the have food severe your with and or a i is so because of this that it bad mild some known
    every without mujhe mera meri mere usko koi bad serious what which has had mention mentioned se to anything something everything many few other kisi kuch kis usse isse inse unse""".split())
# "cheez" is a thing after "kisi" and the like, and cheese otherwise
_CHEESE = re.compile(r"(?<!\w)(?:cheez|chiz|चीज़|चीज़|चीज)(?!\w)(?=[^.;!?]{0,20}al+erg)|(?<=allergic to )(?:cheez|chiz)\b")
_SOME = re.compile(r"(?:kisi|kisee|kuch|kuchh|ek|is|us|iss|uss|koi|wal[aei]|har|aur|aisi|किसी|कुछ|इस|उस|एक|हर)\s*(?:bhi\s*|भी\s*)?$")


@functools.cache
def _dish_words() -> set[str]:
    words = {w for d in catalog().dishes.values() for w in re.findall(r"[a-z]+", d.name.lower())}
    return words | {"roll", "shake", "sandwich", "pizza", "burger", "pasta", "noodles", "cake"}


def _starts_with_allergen(words: list[str]) -> int:
    """How many leading words name an allergen; 0 if the phrase is a dish ("butter chicken")."""
    size = next((n for n in (3, 2, 1) if len(words) >= n and lookup_allergen(" ".join(words[:n]))), 0)
    if not size and words and (words[0].removesuffix("s") in _ODD_ALLERGENS or words[0] in _INGREDIENTS and (
            len(words) == 1 or words[1] in _GOES_ON)):  # "allergic to peanuts, chicken please" asks for chicken
        size = 1
    return 0 if len(words) > size and words[size] in _dish_words() else size


def _listed_before(t: str) -> set[str]:
    """The rest of the list in "an egg, fish and chicken allergy", read backwards from its last member."""
    found: set[str] = set()
    *parts, last = re.split(_SEP, re.split(r"[.;!?:]|\bbut\b", t[-100:])[-1])
    if last.strip():
        return found
    for part in reversed(parts):
        words = part.split()
        size = next((n for n in (3, 2, 1) if len(words) >= n and lookup_allergen(" ".join(words[-n:]))), 0)
        if not size and words and re.fullmatch(_NAMED, words[-1]) and (len(words) == 1 or words[-2] not in _dish_words() | _WISHES):
            size = 1  # but not the chicken of "butter chicken and peanut allergy" or "get me chicken, peanut allergy"
        if not size:
            break
        found.add(" ".join(words[-size:]))
        if len(words) > size:
            break
    return found


def _allergies(t: str) -> set[str]:
    t = _CHEESE.sub(lambda m: "something" if _SOME.search(t[:m.start()]) else "cheese", t)
    t = _DENIED.sub(" ", t)
    t = re.sub(r"\btil(?= (?:then\b|\d{1,2}(?::\d\d)? ?(?:am|pm|baje|o'?clock)\b))", "until", t)  # not sesame
    found: set[str] = set()
    for pattern in _AVOID:
        for m in pattern.finditer(t):
            found.update(re.split(_SEP, m[1]))
    for word, allergen in (("eggless", "egg"), ("celiac", "gluten"), ("coeliac", "gluten")):
        if re.search(rf"\b{word}\b", t):
            found.add(allergen)
    for m in re.finditer(r"\b([a-z]{3,})[\s-]+(?:(?:(se)|ki|ka|ke)\s+)?al+erg(?:y|ies|ic)\b", t):  # "sesame allergy"
        word, after = m[1], t[m.end():]
        if re.match(r"\s*hai [a-z ]{3,30} se\b", after) and word not in _ODD_ALLERGENS:
            continue  # "one dosa, allergy hai peanut se"
        if m[2] and word not in _NOT_ALLERGENS and not lookup_allergen(word):
            named = True  # "chocolate se allergy hoti hai", whatever follows
        elif re.fullmatch(_NAMED, word):  # an allergy whatever follows, except "allergy friendly" and "allergic to nuts"
            named = not re.match(r"[\s-]*(?:friendly|safe|free|info\w*|details?|to|of)\b", after)
        else:
            named = (word not in _NOT_ALLERGENS and not lookup_allergen(word) and not (word in _dish_words() and t[:m.start()].endswith("no "))
                     and "allergy" in m[0] and re.match(r"\s*(?:$|[.,;!?]|please|hai|hoon|and|aur|so)", after))
        if named:
            found.add(word)
        if named or lookup_allergen(word):
            found |= _listed_before(t[:m.start()])
    found.update(w for w in re.findall(r"([\u0900-\u097F]+) se al+erg", t) if w not in ("चीज", "चीज़", "इस", "उस", "इन", "किसी"))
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
    if not found and "?" not in t and re.search(r"\bal+erg(?:y|ic|ies)\b", t):
        # An allergy was mentioned but the sentence was not understood: block every allergen it names.
        found.update(re.findall(_FULL, t))
    return found - {"i", "it", "that", "this", "my", "anything", "nothing", "none", "no", ""}


# ---------------------------------------------------------------- everything else

_MEAT = r"\b(?:chicken|mutton|fish|prawn|crab|rogan|meat|seafood|non[\s-]?veg|egg|and[ae]\b|murg)"
_NO_MEAT = re.compile(rf"(?:{_NEVER}|\bnot\s+|\bnever\s+){_FILL}{_MEAT}\w*(?:{_SEP}{_FILL}{_MEAT}\w*)*+")
_NO_FLESH = re.compile(rf"(?:{_NEVER}|\b(?:not|never|nothing)\s+){_FILL}(?:meat|non[\s-]?veg\w*)"
                       r"|\b(?:meat|maas|non[\s-]?veg\w*)\s+(?:(?:khana|bilkul|bhi|kabhi)\s+){0,2}(?:nahi|nahin|mat)\b")
# "I don't really eat eggs", "nobody eats eggs", "eggs are not ok", "does it contain egg?"
_NO_ANDE = re.compile(r"\band[ae]\b[^,;.!?]{0,30}?\b(?:nahi|nahin|mat)\b")
_NO_EGGS = re.compile(r"(?:n't|\b(?:dont|not|never|nobody|no one|none))\b(?! mind)(?:(?!\bbut\b)[^,;.!?]){0,30}?\beggs?\b"
                      r"|\beggs? (?:(?:is|are) not|isn't|aren't)\b|\b(?:does|do|is|are|any|contains?)\b[^,;.!?]*\beggs?(?: in [^,;.!?]*)?\s*\?")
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
    t = _in_digits(_clean(text))
    wish = Wish()
    wish.max_total, arriving = _price(t)
    wish.max_eta_minutes = _minutes(t) or arriving
    allergens = _allergies(t)

    liked = t
    for pattern in (_NO_ANDE, _NO_MEAT, _NO_FLESH, _NO_EGGS, *_AVOID):  # "vegetarian, no eggs, no chicken" does not ask for either
        liked = pattern.sub(" ", liked)
    vegetarian = re.search(rf"{_NOT}\b(?:vegetarians?|pure veg|only veg|sirf veg|veg only|veg food only|shakahari|vegan|(?:i am|i'm|im) (?:a )?veg)\b", t)
    eats_eggs = re.search(r"\b(?:eats?|have|take) eggs?\b|\beggs? (?:is |are )?(?:ok|okay|fine|allowed)\b|\band[ae] (?:(?:bhi|to) )?(?:khat[aie]|chaleg[ai]|chalenge|theek|ok)\b", liked)
    if re.search(rf"{_NOT}\bvegan\b", t) and eats_eggs:
        allergens.add("dairy")
    if eats_eggs and (vegetarian or re.search(rf"{_NOT}\bjain\b", t)) or re.search(rf"{_NOT}\beggetarian\b", t):
        wish.diet = "eggetarian"
    elif not re.search(_MEAT, liked):  # "one vegetarian thali and a chicken biryani" must not ban the chicken
        if re.search(rf"{_NOT}\bjain\b", t):
            wish.diet = "jain"
        elif vegetarian:
            wish.diet = "veg"
        if re.search(rf"{_NOT}\bvegan\b", t):
            allergens |= {"dairy", "egg"}
    if not wish.diet and _NO_FLESH.search(t) and not re.search(_MEAT, re.sub(r"\b(?:eggs?|anda)\b", " ", liked)):
        wish.diet = "eggetarian"  # the mildest diet without meat; the assistant can still choose stricter food
    wish.allergens = sorted(allergens)

    if re.search(r"\b(?:less|not (?:too |so |very |much |too much |really |that )?|non|kam|low|no|nothing(?: too| very)?|not a fan of"
                 r"|(?<!n't )(?<!dont )(?<!not )(?<!never )(?:avoid(?:ing)?|hate|dislike)(?: too| very| so| much){0,2})[\s-]*(?:spicy|spice|teekha|mirchi)\b|\bmild\b"
                 r"|\b(?:spicy|teekha|tikha|mirchi) (?:thoda )?kam\b(?!\s+(?:price|daam|dam|paise|paisa|budget|rate|cost|time|samay|rupaye|oil|tel|mat|nahi)\b)"
                 r"|(?:n't|\bdont|\bcant|\bcannot|\bnot) (?:want|like|eat|make|need|have|send|give|handle|take|tolerate|stand)(?: (?:me|it|them|that|this|anything|something|any|too|very|so|much)){0,3} (?:spicy|spice)\b"
                 r"|\b(?:spicy|teekha|tikha|mirchi) (?:(?:bilkul|khana|bhi|zyada|pasand) )?(?:nahi|nahin|mat)\b", t):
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
    "confirm the order", "confirm my order", "i confirm", "order it now", "book it", "order", "order this", "place this order",
    "place kar do", "place kardo", "place karo", "confirm kardo", "mangwa do", "mangwa lo", "i approve", "approve it",
    *(f"go ahead and {x}" for x in ("order", "order it", "place it", "place the order", "place my order", "confirm", "confirm it"))])
_POLITE = _any(["please", "pls", "plz", "thanks", "thank you", "bhai", "sir", "now", "perfect", "great"])


def is_yes(text: str) -> bool:
    """A plain yes and nothing else. "Yes but make it two" is a change, not consent."""
    t = re.sub(r"[^\w\s]", " ", _clean(text))
    if "?" in text or re.search(r"\bha\s+ha\b", t):  # laughing is not agreeing
        return False
    return re.fullmatch(rf"\s*+(?:(?:{_YES}|{_POLITE})\s*+)++", t) is not None \
        and re.fullmatch(rf"\s*+(?:{_POLITE}\s*+)++", t) is None


def orders_by_name(text: str) -> bool:
    """"Place the order" is consent whatever Genie asked last. A bare "yes" or "go ahead" is not."""
    return is_yes(text) and re.search(r"\b(?:place|confirm) (?:the |my |this )?order\b|\border (?:place|confirm) kar", _clean(text)) is not None


# Consent is default-deny: every question or offer Genie made must be about placing the order and nothing else.
_ASKS = re.compile(r"\?|\b(?:let me know|if you|you can also|i (?:can|could)|would you|do you want|want me|shall (?:i|we)|should i|tell me|or else|just say|(?:say|reply) yes"
                   r"|(?:haan|yes|ji) (?:bol|kah|keh)\w*|agar|chah(?:iye|ein|e|o|te|ti|enge|engi)|bata\w*|sakt[aei])\b|haan (?:कह|बोल)")
_ABOUT_ORDER = re.compile(r"\b(?:place|confirm|approve|proceed|raise|increase|order|limit)\b")
# Every word a question about nothing but the order may use. One unknown word ("coffee", "sasta") and a yes does not count.
_ORDER_TALK = set("""say yes reply just please shall should i we me you your would like want do does is it this that the to for of if and or
    so now ready okay ok sir let know go ahead with place confirm approve proceed raise increase limit budget order everything all look looks good fine
    correct right tap check review receipt button kya aap aapka aapko main mai mein ye yeh ise is isse to toh bas ab abhi agar sab theek hai hain hoon han haan ji bhai
    bol bolo bole bolen bolein boliye bata batao bataiye kah kahe kahen kahein kahiye kahenge kar karu karun karoon karo kare karen karein karna karne
    kar de dein den doon dun do dijiye ke ki ka ko liye chahiye chahe chahein chahte chahti chahenge chahengi badha badhana badhaun हाँ कहें बोलें करने
    लिए करूँ करूं करें दूँ दूं आप इसे इस यह चाहेंगे चाहते हैं करना बोलिए कहिए""".split())
_ABOUT_MORE = re.compile(r"\b(?:add|swap|change|replace|switch|remove|reduce|another|different|cheaper|else|instead|also|too|as well|bhi|aur|more"
                         r"|look(?:ing)? for|search|find|try|milder|spicier|order (?:a|an|some|one|two)|with that|along with)\b")


def asks_only_to_order(said: str) -> bool:
    asking = [s for s in _sentences(said) if _ASKS.search(s)]
    return all(not _ABOUT_MORE.search(s) and (_only_the_order(s) or all(
        _only_the_order(c) for c in re.split(r"[,;:]|\s[-–—]\s", s) if _ASKS.search(c))) for s in asking)


def _sentences(said: str) -> list[str]:
    return re.findall(r"[^.!?]+[.!?]*", re.sub(r"[\"“”‘*]|(?<!\w)'|'(?!\w)", "", _clean(said.replace("\n", ". "))))


def _only_the_order(asked: str) -> bool:
    asked = re.sub(r"(?:\brs\.?|₹)\s*\d[\d,]*", " ", asked)
    return _ABOUT_ORDER.search(asked) is not None and set(re.findall(r"[^\s.,;:!?'\"“”‘()*-]+", asked)) <= _ORDER_TALK


def invites_an_order(said: str) -> bool:
    return any(_ASKS.search(s) and _only_the_order(s) for s in _sentences(said)) or \
        re.search(r"\bsay yes\b|\b(?:shall|should) i (?:place|confirm)\b|\bto (?:place|confirm) (?:the|your|this) order\b", _clean(said)) is not None


def claims_an_order(said: str) -> bool:
    """Genie says that an order was placed. Past forms only: "once it is placed" is not a claim."""
    done = re.compile(r"\bplaced (?:the|your|an|this) order\b|\border\b[^.!?]{0,40}\b(?:is|has been|was|got)\b(?: now| been)? (?:placed|confirmed)\b"
                      r"|\bi(?:'ve| have)? (?:just )?ordered\b"
                      r"|\border (?:placed|confirmed)\b|\border (?:place |confirm )?ho gay[ai]\b|\bon (?:its|the) way\b")
    return any((m := done.search(s)) and not re.search(r"\b(?:not|once|after|until|when|will|before|if|nahi)\b|n't\b", s[:m.end()])
               for s in re.split(r"[.!?\n]", _clean(said)))


def claims_a_pick(said: str) -> bool:
    """"I picked the khichdi." True only if it is in the cart, which the caller checks."""
    return re.search(r"\bi(?:'ve| have| just)? (?:picked|added|chosen|chose|selected)\b|^(?:added|picked)\b"
                     r"|\b(?:add|pick|select|choose) kar (?:di|liy|li)\w*|\bchun[aei]? (?:hai|liya|li)\b", _clean(said)) is not None


_DID = r"(?:added|changed|updated|swapped|replaced|removed|increased|reduced|cleared|emptied)"


def claims_a_change(said: str) -> bool:
    """"I added a second dosa", "Removed the dosa", "Your cart now has 2". The caller knows whether the cart really changed.
    A sentence about a limit, or about why something was picked earlier, claims nothing new."""
    now = [s for s in _sentences(said) if "?" not in s
           and not re.search(r"\b(?:because|since|earlier|budget|limit|price|allerg\w*|diet|time|minutes?|preferences?|nothing|choose from|options?|ideas?)\b", s)]
    return any(claims_a_pick(s) or re.search(
        rf"\bi(?:'ve| have)?(?: (?:just|also|now|already|successfully|gone ahead and))* (?:{_DID}|made it)\b|^\W*(?:(?:sure|done|okay|ok|great)\W+)?{_DID}\b"
        rf"|\b(?:has|have) been {_DID}\b|\b{_DID}\W*$|\bcart now (?:has|contains|includes)\b|\byou now have\b"
        r"|(?:\b(?:hata|badal|jod|daal|dal)|हटा|बदल|जोड़|जोड़|डाल) (?:di|diya|diye|दिया|दी|दिए)(?!\w)", s) for s in now)


_FRIEND = (r"(?:friends?|dost(?:on)?|yaar|guests?|mehmaan|colleagues?|roommate|neighbou?r|brother|sister|bhai|behen|cousin|wife|husband|partner|girlfriend|boyfriend"
           r"|mom|mother|mummy|dad|father|papa|son|daughter|kids?|child(?:ren)?|uncle|aunty?|someone else|somebody else)")
_FOR_FRIEND = (rf"(?:for (?:(?:a|my|our|the|mere|meri) )?(?:(?:best|good|old|little|small|younger|elder|big) )?{_FRIEND}"
               rf"|(?:(?:mere|meri|ek|kisi|apne|apni) )?(?:(?:chote|choti|bade|badi) )?{_FRIEND} (?:ke|k) (?:liye|lie))\b")
_JUST_SAYING = r"(?:(?:yes|yeah|yep|haan|han|ji|ok|okay|sure|please|thanks|thank you|it'?s|it is|this is|that is|that'?s|ye|yeh|hi|hai|a treat|actually)\b)"


def is_for_a_friend(text: str) -> bool:
    """A plain answer to "is it for a friend?" and nothing else, like `is_yes`: "a dosa for my wife" is a new wish."""
    t = " ".join(re.sub(r"[^\w\s']", " ", _clean(text)).split())
    return "?" not in text and re.fullmatch(rf"(?:{_JUST_SAYING}\s*)*+{_FOR_FRIEND}\s*(?:{_JUST_SAYING}\s*)*+", t) is not None


def mentions_a_friend(text: str) -> bool:
    """"Yes for my friend, she is allergic to dairy": more than a plain answer. "No, not for my friend" is none."""
    t = _clean(text)
    return re.search(rf"\b{_FOR_FRIEND}|\b(?:my|mera|mere|meri) {_FRIEND}\b", t) is not None and not re.search(
        r"^\W*(?:no|nah|nope|nahi|nahin|never)\b|\b(?:not|never) for\b|n't for\b|\b(?:liye|lie) (?:nahi|nahin|mat)\b", t)


_ME = r"(?:i am|i'm|im|main?)\b.{0,25}\b(?:veg\w*|jain|shakahari|eggetarian)|\bfor me\b|\bmere liye\b"


def is_about_me(text: str) -> bool:
    """"I am vegetarian, so a thali for me too", in an order for a friend. "Only veg please" and "she is vegetarian" are about the order."""
    return re.search(rf"\b{_ME}", _clean(text)) is not None


def is_not_for_a_friend(text: str) -> bool:
    """They take it back: "no, it is not for a friend", "it's for me", "forget my friend"."""
    t = _clean(text)
    return re.search(rf"(?:\b(?:not|never)|n't) (?:meant )?for (?:(?:a|my|the|any) )?{_FRIEND}\b|\bforget (?:about )?(?:(?:a|my|the) )?{_FRIEND}\b"
                     rf"|\b{_FRIEND} (?:ke|k) (?:liye|lie) (?:nahi|nahin)\b|\b(?:it'?s|it is|this is|that is) (?:only |just )?for (?:me|myself)\b(?! (?:too|also|and)\b)"
                     r"|\b(?:mere|apne|khud ke) (?:liye|lie) (?:hi )?hai\b", t) is not None


def is_for_me(text: str) -> bool:
    """"Something for me now". Nobody else is meant."""
    t = _clean(text)
    return re.search(r"\b(?:for me|for myself|mere liye|apne liye)\b", t) is not None and re.search(rf"\b{_FRIEND}\b", t) is None


def asks_for_more(text: str) -> bool:
    """"Something sweet for my friend" is a new wish, not an answer."""
    return re.search(r"\b(?:some(?:thing)?|anything|else|get|give|order|want|need|show|find|kuch|kuchh|chahiye|dikha\w*|cancel|instead)\b", _clean(text)) is not None


def says_not_sold(said: str) -> bool:
    """"Egg fried rice is not sold here." A claim about the menus, which the caller checks."""
    return re.search(r"(?:\bnot|n't) (?:\w+ ){0,3}(?:sold|menus?)\b|\boff the menu\b"
                     r"|\bno (?:\w+ ){0,5}(?:sells?|makes?|serves?)\b(?![^.!?]*\b(?:without|safe|free)\b)", _clean(said)) is not None


def gives_the_reason(said: str) -> bool:
    """Does Genie say that an allergy or the diet is why? If this misses a wording, the user reads the reason twice, never not at all."""
    return re.search(r"\bcontain|\ballerg|\bunsafe\b|\b(?:not|n't|isn't) (?:\w+ )?safe\b|\bdiet|\bnon[ -]?veg|\bnot (?:\w+ )?(?:veg|jain)|\bwithout\b|\bfree\b"
                     r"|\bmein (?:\w+ ){1,2}hai\b|एलर्जी", _clean(said)) is not None


def sets_quantity(text: str) -> bool:
    """"Make it two" means two in all. "Two more" means two on top."""
    t = _clean(text)
    return bool(re.search(r"\b(?:make|instead|only|change|kar do)\b", t)) and not re.search(r"\b(?:more|another|extra|aur|add)\b", t)


def changes_a_limit(text: str) -> bool:
    """"45 minutes is fine" may raise a time limit said earlier. "Why 45 minutes?" may not."""
    return _CHANGES.search(_clean(text)) is not None


_HINGLISH = re.compile(r"\b(?:kuch|hai|hain|nahi|nahin|mujhe|chahiye|karo|kardo|kar do|andar|aur|bhai|wala|wali|teekha|kya|koi|haan|"
                       r"dena|bata(?!ta)\w*|mangwa\w*|khana|accha|achha|achcha|acha|bhi|yaar|hoon|kitna|kahan|jaldi|meetha|karna|"
                       r"ka|kar|kuchh|dijiye|dijie|kijiye|rahega|rahi|rahe|peen[ae]|aap|aapk[aei]|mera|toh|thoda|zyada|yeh|woh|milega|dikha\w*)\b")


def language(text: str, earlier: str = "") -> str:
    """Which language to answer in. A prompt rule alone did not hold (see evals), so code decides."""
    if has_devanagari(text):
        return "Hindi in Devanagari script"
    if _HINGLISH.search(text.lower()):
        return "Hinglish"
    if earlier and len(text.split()) <= 2:  # "300" or "dosa" says nothing: keep the language of the chat
        kept = language(earlier)
        return "Hinglish" if kept.startswith("Hindi") and re.search(r"[a-z]", text.lower()) else kept  # they switched to English letters
    return "English"
