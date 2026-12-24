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

_NOISE = set("""allergy allergies allergic allergen intolerant intolerance sensitive sensitivity free no none nil na n a an not
    any all to of the my i am have is are severe mild products product items food contains containing with nothing se hai""".split())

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


def read_allergens(entries) -> tuple[set[str], set[str]]:
    """Split what people wrote into allergens the data tracks and words it does not.

    "peanut allergy", "peanuts, milk" and "मूंगफली" must all block dishes, so every entry is searched for known
    words. Whatever is left over is never dropped silently: see `untracked` in Rules."""
    tracked: set[str] = set()
    untracked: set[str] = set()
    for entry in entries or []:
        text = to_latin(str(entry).lower())
        for part in re.split(r"[,;/&+\n]|\b(?:and|or|aur|ya)\b", text):
            # Only ASCII symbols go: a word in any other script must survive.
            words = re.sub(r"[\x00-\x60\x7b-\x7f\ud800-\udfff]", " ", part).split()
            left, i = [], 0
            while i < len(words):
                for size in (3, 2, 1):  # longest first: "peanut butter" is peanut, not dairy
                    if hit := lookup_allergen(" ".join(words[i:i + size])):
                        tracked.update(hit)
                        i += size
                        break
                else:
                    if words[i] not in _NOISE:
                        left.append(words[i])
                    i += 1
            if left:
                untracked.add(" ".join(left)[:40])
    return tracked, untracked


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


def blocked_reasons(dish, rules: Rules) -> list[str]:
    reasons = []
    if diet := diet_violation(dish, rules.diet):
        reasons.append(diet)
    if hits := allergen_violations(dish, rules.allergens):
        reasons.append("contains " + ", ".join(hits))
    for word in sorted(rules.untracked):  # no data, but "Fish Fry" speaks for itself
        if len(word) > 2 and word.removesuffix("s") in dish.name.lower():
            reasons.append(f"is named after {word}")
    return reasons
