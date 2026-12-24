"""Safety rules as plain functions. No model, no database, no network.

Every door into the system (web, REST, MCP) goes through these, so a prompt
can never talk its way past them.
"""
import re
from dataclasses import dataclass

from .hindi import to_latin

ALLERGENS = ("dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish")

# What people actually say. Keys are singular; plurals are handled in the lookup.
_SYNONYMS = {word: found for found, words in {
    ("peanut",): "groundnut, moongphali, mungfali, moongfali, peanut butter, peanut oil",
    ("peanut", "tree_nut"): "nut",
    ("tree_nut",): "tree nut, treenut, dry fruit, cashew, kaju, almond, badam, walnut, akhrot, pista, pistachio, "
                   "hazelnut, pecan, macadamia, brazil nut, pine nut, cashew nut",
    ("dairy",): "milk, doodh, lactose, casein, whey, paneer, cheese, butter, makhan, ghee, curd, dahi, yogurt, yoghurt, "
                "cream, malai, khoya, mawa, milk product",
    ("gluten",): "wheat, gehu, maida, atta, sooji, suji, rava, semolina, barley, rye, bread, celiac, coeliac",
    ("soy",): "soya, soybean, soya bean, tofu, soy sauce, soya sauce",
    ("egg",): "anda, ande, mayonnaise, mayo, egg white, egg yolk",
    ("shellfish",): "shell fish, seafood, prawn, shrimp, crab, lobster, jhinga, crustacean",
}.items() for word in words.split(", ")}

# People also write "none" or "no allergy, just not too spicy" in an allergy box. That is not an allergy.
# Only these words may stand between "no" and "allergy": "no fish, severe allergy" is an allergy.
_NO_ALLERGY = re.compile(r"\b(?:no|not|nil|zero|without|koi|dont have|do not have|havent got)\s+(?:(?:any|an?|known|other|food|such|real|specific|really|have|got) ){0,3}"
                         r"al+erg\w*(?: (?:nahi|nahin|hai|as such|at all|that i know of|to (?:anything|any food|any|food)))*|\bal+erg\w* (?:nahi|nahin|none|nil)\b")
# Words that name no food, so dropping them can never drop an allergy.
_NOISE = set("""but except too so just only please very really else such anything everything nope nill na dont don t m im ve got we they them
    koi kuch nahi nahin as at it be should allergy allergies allergic allergen intolerant intolerance sensitive sensitivity free no none nil na n a an not
    any all to of the my i am have is are severe mild products product items food foods contains containing with nothing se hai hoon mujhe par lekin chahiye
    like love prefer enjoy dislike hate avoid avoiding eat eating cant can cannot never without other thing things that this know keep me for fan
    give gives make makes sick rash hives reaction upsets stomach because""".split())
# A taste is default-deny: every word must be on these lists. One other word ("rash", "mushrooms") and it stays an allergy.
_HOW = set("spicy spice spiciness teekha tikha mild light oily crispy crunchy tangy salty sweet sour hot".split())
_WHAT = set("oil salt sugar masala spices mirchi chilli".split())  # these can be real allergies: "no chilli" stays one
_LESS = {"less", "kam", "low", "mild"}
_MUCH = _LESS | set("light too much extra more zyada thoda little bit medium".split())
_NEVER = set("no not nothing dont cant cannot never without nahi nahin avoid avoiding hate dislike".split())
_FEEL = _NEVER | {"like", "love", "prefer", "enjoy", "pasand"}
_TASTE_TALK = _HOW | _WHAT | _MUCH | _FEEL | set("""but just only please i am m a of fan do can eat want take have handle food foods keep it
    very so really any my me main mujhe hai hoon par lekin chahiye khana is with for""".split())
_ILL = re.compile(r"al+erg|intoleran|sensitiv|reaction|rash|hives|sick|upset")

# Higher rank = stricter. Each level allows a subset of the one below it.
DIET_RANK = {"nonveg": 0, "eggetarian": 1, "veg": 2, "jain": 3}


def lookup_allergen(phrase: str) -> tuple[str, ...]:
    """The tracked allergens a word or short phrase stands for, or nothing."""
    for form in (phrase, phrase.removesuffix("s"), phrase.removesuffix("es")):
        if form.replace(" ", "_") in ALLERGENS:
            return (form.replace(" ", "_"),)
        if form in _SYNONYMS:
            return _SYNONYMS[form]
    return ()


def _is_taste(said: list[str], ill: bool) -> bool:
    words = set(said)
    if not words <= _TASTE_TALK or ill and not words & _LESS:  # "peanut allergy, less spicy" still holds a taste
        return False
    for i, word in enumerate(said):  # "less chilli" and "mirchi kam" are tastes; "chilli, not too spicy" names an allergy
        if word in _WHAT and not (i and said[i - 1] in _MUCH - {"too"} or said[i + 1:] in (["kam"], ["zyada"])):
            return False
    return bool(words & _WHAT or words & _HOW and words & (_MUCH | _FEEL))


def _read(entries) -> tuple[set[str], set[str], list[str]]:
    """Allergens the data tracks, allergies it does not, and tastes that were typed in the wrong box."""
    tracked: set[str] = set()
    untracked: set[str] = set()
    tastes: list[str] = []
    for entry in entries or []:
        text = _NO_ALLERGY.sub(" ", re.sub(r"n['’]t\b", "nt", to_latin(str(entry).lower())))
        for part in re.split(r"[,;/&+\n]|\b(?:and|or|aur|ya)\b", text):
            # Only ASCII symbols go: a word in any other script must survive.
            words = re.sub(r"[\x00-\x60\x7b-\x7f\ud800-\udfff]", " ", part).split()
            said, left, i, named = [], [], 0, False
            while i < len(words):
                for size in (3, 2, 1):  # longest first: "peanut butter" is peanut, not dairy
                    if hit := lookup_allergen(" ".join(words[i:i + size])):
                        tracked.update(hit)
                        named = True
                        i += size
                        while said and said[-1] in _NEVER:  # the "no" of "no peanuts" is used up
                            said.pop()
                        break
                else:
                    said.append(words[i])
                    if words[i] not in _NOISE:
                        left.append(words[i])
                    i += 1
            if named and _ILL.search(part):  # "mild peanut allergy, less spicy": that allergy is taken care of
                said = [w for w in said if not _ILL.match(w) and w not in ("to", "mild")]
            if _is_taste(said, _ILL.search(text) is not None):
                taste = re.sub(r"^(?:(?:but|just|only|please|par|lekin|hai)\s+)+", "", " ".join(said))
                tastes.append(taste if "too" not in said or set(said) & (_NEVER | _LESS) else f"not {taste}")
            elif left:
                untracked.add(" ".join(left)[:40])
    return tracked, untracked, tastes


def read_allergens(entries) -> tuple[set[str], set[str]]:
    """Split what people wrote into allergens the data tracks and words it does not.

    "peanut allergy", "peanuts, milk" and "मूंगफली" must all block dishes, so every entry is searched for known
    words. Whatever is left over is never dropped silently: see `untracked` in Rules. Read free text only once:
    "allergic to extra masala" is stored as "extra masala", which on its own would look like a taste."""
    return _read(entries)[:2]


def says_ill(text: str) -> bool:
    return _ILL.search(_NO_ALLERGY.sub(" ", re.sub(r"n['’]t\b", "nt", to_latin(text.lower())))) is not None


def tastes_in(entries) -> list[str]:
    """The entries that are really tastes: "not allergy but not too spicy" -> "not too spicy"."""
    return _read(entries)[2]


def normalise_diet(diet: str) -> str:
    key = str(diet).lower().replace("-", "").replace("_", "").replace(" ", "")
    key = {"vegetarian": "veg", "nonvegetarian": "nonveg", "eggitarian": "eggetarian"}.get(key, key)
    if key not in DIET_RANK:
        raise ValueError(f"Unknown diet '{diet}'. Use veg, jain, eggetarian or nonveg.")
    return key


def stricter_diet(a: str, b: str | None) -> str:
    return a if b is None or DIET_RANK[a] >= DIET_RANK[b] else b


@dataclass(frozen=True)
class Rules:
    """What an order must satisfy. Profile rules can be tightened, never loosened."""
    diet: str
    allergens: frozenset[str]
    untracked: frozenset[str] = frozenset()  # allergies the menu data knows nothing about

    def tighten(self, diet: str | None = None, allergens=()) -> "Rules":
        tracked, untracked = read_allergens(allergens)
        return Rules(
            diet=stricter_diet(self.diet, normalise_diet(diet) if diet else None),
            allergens=self.allergens | tracked,
            untracked=self.untracked | untracked,
        )


def diet_violation(dish, diet: str) -> str | None:
    if diet == "jain" and not (dish.jain_friendly and dish.veg_type == "veg"):
        return "not Jain-friendly"
    if diet == "veg" and dish.veg_type != "veg":
        return "contains egg" if dish.veg_type == "egg" else "not vegetarian"
    if diet == "eggetarian" and dish.veg_type == "nonveg":
        return "not eggetarian"
    return None


def allergen_violations(dish, allergens) -> list[str]:
    present = set(dish.allergens)
    if dish.veg_type == "egg":  # belt and braces if a row ever misses the tag
        present.add("egg")
    return sorted(present & set(allergens))


def named_after(dish, untracked) -> list[str]:
    """No data on fish, but "Fish Fry" speaks for itself."""
    words = {w for entry in untracked for w in ([w for w in entry.split() if w not in _NOISE | _TASTE_TALK] or [entry])}
    return sorted(w for w in words if len(w) > 2 and w.removesuffix("s") in dish.name.lower())


def blocked_reasons(dish, rules: Rules) -> list[str]:
    reasons = []
    if diet := diet_violation(dish, rules.diet):
        reasons.append(diet)
    if hits := allergen_violations(dish, rules.allergens):
        reasons.append("contains " + ", ".join(hits))
    if names := named_after(dish, rules.untracked):
        reasons.append("is named after " + ", ".join(names))
    return reasons
