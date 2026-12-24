"""Every pair of foods in every sentence shape. Hand-picked examples kept missing cases that this grid finds at once:
"egg and chicken allergy" once lost the egg."""
import itertools

import pytest

from app import wish
from app.guard import lookup_allergen

FOODS = "peanut nuts milk doodh egg gluten soy prawn fish sesame garlic chicken rice paneer dal".split()
ONE = ["I have a {} allergy", "{} allergy but I want dosa", "I have {} allergies", "I am {} allergic", "{}-allergy", "{} allergy (severe)",
       "I have a {} allergy can you find dinner", "allergic to {}", "mujhe {} se allergy hai, kuch spicy", "my {} allergy is severe"]
TWO = ["I have a {} and {} allergy", "{} or {} allergy", "{}, {} allergy", "I am allergic to {} and {}", "allergic to {}, {}", "allergy: {}, {}",
       "mujhe {} aur {} se allergy hai", "I'm {} and {} allergic", "get me dosa. {} and {} allergy", "{} & {} allergy, get me biryani",
       "I have a {} and {} allergy but want something spicy", "I am allergic to {} and also {}"]
NONE = ["I don't have a {} allergy", "no {} allergy", "I am not allergic to {}", "never had a {} allergy", "{} biryani please"]


def meaning(word):
    return set(lookup_allergen(word)) or {word}


def read(text):
    return set().union(*map(meaning, wish.read(text).allergens))


@pytest.mark.parametrize("shape", ONE + TWO)
def test_no_allergy_is_ever_lost(shape):
    lost = [text for foods in itertools.permutations(FOODS, shape.count("{}"))
            if not set().union(*map(meaning, foods)) <= read(text := shape.format(*foods))]
    assert lost == []


@pytest.mark.parametrize("shape", NONE)
def test_no_allergy_is_made_up(shape):
    assert [text for food in FOODS if read(text := shape.format(food))] == []


@pytest.mark.parametrize("text,allergens", [
    ("butter chicken and peanut allergy", {"peanut"}), ("get me chicken, peanut allergy", {"peanut"}), ("allergic to peanuts, chicken please", {"peanut"}),
    ("allergic to peanuts, chicken biryani please", {"peanut"}), ("I am allergic to peanuts and want rice", {"peanut"}),
    ("get me rice allergic to peanuts", {"peanut"}), ("allergy friendly chicken curry", set())])
def test_a_wish_beside_an_allergy_is_not_an_allergy(text, allergens):
    assert read(text) == allergens
