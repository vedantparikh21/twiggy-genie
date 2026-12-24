"""Safety rules as plain functions. No model, no database, no network.

Every door into the system (web, REST, MCP) goes through these, so a prompt
can never talk its way past them.
"""
import re
from dataclasses import dataclass

ALLERGENS = ("dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish")

_SYNONYMS = {
    "peanuts": ["peanut"], "groundnut": ["peanut"], "groundnuts": ["peanut"],
    "moongphali": ["peanut"], "mungfali": ["peanut"],
    "nut": ["peanut", "tree_nut"], "nuts": ["peanut", "tree_nut"],
    "tree nut": ["tree_nut"], "tree nuts": ["tree_nut"], "dry fruits": ["tree_nut"],
    "walnut": ["tree_nut"], "walnuts": ["tree_nut"], "pista": ["tree_nut"], "pistachio": ["tree_nut"],
    "cashew": ["tree_nut"], "cashews": ["tree_nut"], "almond": ["tree_nut"],
    "almonds": ["tree_nut"], "kaju": ["tree_nut"], "badam": ["tree_nut"],
    "milk": ["dairy"], "lactose": ["dairy"], "paneer": ["dairy"], "doodh": ["dairy"],
    "cheese": ["dairy"], "butter": ["dairy"], "ghee": ["dairy"], "curd": ["dairy"], "dahi": ["dairy"],
    "wheat": ["gluten"], "maida": ["gluten"],
    "soya": ["soy"], "soybean": ["soy"],
    "eggs": ["egg"], "anda": ["egg"],
    "prawn": ["shellfish"], "prawns": ["shellfish"], "shrimp": ["shellfish"],
    "crab": ["shellfish"], "shell fish": ["shellfish"], "seafood": ["shellfish"],
}

# Higher rank = stricter. Each level allows a subset of the one below it.
DIET_RANK = {"nonveg": 0, "eggetarian": 1, "veg": 2, "jain": 3}


def read_allergens(words) -> tuple[set[str], set[str]]:
    """Split words into allergens the data tracks and ones it does not.

    The second set is never dropped silently: see `untracked` in Rules."""
    tracked: set[str] = set()
    untracked: set[str] = set()
    for word in words or []:
        key = " ".join(re.sub(r"[^a-z ]", " ", str(word).lower().replace("_", " ")).split())[:40]
        if key.replace(" ", "_") in ALLERGENS:
            tracked.add(key.replace(" ", "_"))
        elif key in _SYNONYMS:
            tracked.update(_SYNONYMS[key])
        elif key and key not in ("none", "no", "nil", "na", "nothing"):
            untracked.add(key)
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
        if word.rstrip("s") in dish.name.lower():
            reasons.append(f"is named after {word}")
    return reasons
