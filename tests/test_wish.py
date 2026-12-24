"""The wish reader is plain code, so it can be tested phrase by phrase."""
import time

import pytest

from app.guard import read_allergens
from app.wish import is_yes, language, read


@pytest.mark.parametrize("text,expected", [
    ("order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian",
     {"max_total": 300, "max_eta_minutes": 30, "diet": "veg", "allergens": ["peanuts"]}),
    ("kuch teekha 300 ke andar, 30 min mein, mungfali nahi",
     {"max_total": 300, "max_eta_minutes": 30, "allergens": ["mungfali"]}),
    ("under 30 minutes please", {"max_eta_minutes": 30}),        # a time, not Rs 30
    ("max ₹1,200 for 4 people", {"max_total": 1200}),
    ("raise it to 500", {"max_total": 500}),
    ("no nuts or dairy", {"allergens": ["dairy", "nuts"]}),
    ("I'm allergic to sesame", {"allergens": ["sesame"]}),       # not tracked, still not dropped
    ("vegan bowl", {"diet": "veg", "allergens": ["dairy", "egg"]}),
    ("no onions", {}), ("no thanks", {}), ("I had this 30 minutes ago", {}), ("not allergic to nuts", {}),
    ("one vegetarian thali and a chicken biryani", {}),          # must not ban the chicken
    # Everything below was misread once (found by an adversarial review).
    ("I'm lactose intolerant", {"allergens": ["lactose"]}),
    ("alergic to peanuts", {"allergens": ["peanuts"]}),
    ("allergy: peanut, soy", {"allergens": ["peanut", "soy"]}),
    ("my allergies are peanut and milk", {"allergens": ["milk", "peanut"]}),
    ("allergic to peanut, tree nut, and soy", {"allergens": ["peanut", "soy", "tree nut"]}),
    ("allergic to both milk and eggs", {"allergens": ["eggs", "milk"]}),
    ("don't want peanuts", {"allergens": ["peanuts"]}),
    ("mujhe doodh se allergy hai", {"allergens": ["doodh"]}),
    ("allergic to peanuts and milk so get me a dosa", {"allergens": ["milk", "peanuts"]}),
    ("no nuts I have milk allergy", {"allergens": ["milk", "nuts"]}),
    ("not allergic to nuts but allergic to milk", {"allergens": ["milk"]}),
    ("I'm allergic to peanuts, butter chicken please", {"allergens": ["peanuts"]}),   # the dish is not an allergy
    ("allergic to peanuts, want chicken biryani", {"allergens": ["peanuts"]}),
    ("I have no allergies", {}), ("my allergy is bad", {}), ("I am not vegetarian", {}), ("non-jain food", {}),
    ("मुझे मूंगफली से एलर्जी है, 300 रुपये से कम में कुछ तीखा", {"max_total": 300, "allergens": ["mungfali"]}),
    ("biryani under 1.5k", {"max_total": 1500}), ("under 300, no wait, under 500", {"max_total": 500}),
    ("max 2 rotis", {}), ("spice level max 3", {}), ("under 300 calories", {}), ("not less than 300", {}),
    ("deliver within 40", {"max_eta_minutes": 40}), ("in 1.5 hours", {"max_eta_minutes": 90}),
    ("deliver in 1 hour 30 minutes", {"max_eta_minutes": 90}), ("not more than 30 min", {"max_eta_minutes": 30}),
    ("the last order took 50 minutes, want it in 30 min", {"max_eta_minutes": 30}), ("deliver after 30 minutes", {}),
])
def test_limits_are_read_from_plain_text(text, expected):
    assert read(text).clauses() == expected


@pytest.mark.parametrize("text,quantity", [("make it two", 2), ("chicken biryani for two", 2),
                                           ("order 10 paneer biryanis", 10), ("ready in 30 minutes", None),
                                           ("do dosa", 2), ("do you have dosa", None)])
def test_quantity(text, quantity):
    assert read(text).quantity == quantity


@pytest.mark.parametrize("text", ["yes", "Yes please!", "haan ji", "ok, place the order", "theek hai", "confirm", "yes sir", "go for it",
                                  "yes pls", "confirm order", "हाँ", "जी हाँ"])
def test_a_plain_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", ["yes but make it two", "yes?", "no", "not yes", "yes and add raita", "please", "",
                                  "ok wait", "हाँ लेकिन दो"])
def test_not_consent(text):
    assert not is_yes(text)


@pytest.mark.parametrize("text", ["no peanuts" + " ," * 290 + " x", "egg, " * 119, "soy , , " * 74,
                                  "confirm kar do " * 39 + "x", "allergic " * 60, "1," * 300])
def test_no_message_can_hang_the_server(text):
    started = time.perf_counter()
    read(text), is_yes(text)
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize("words,tracked,untracked", [
    (["मूंगफली"], {"peanut"}, set()), (["peanut allergy"], {"peanut"}, set()), (["peanut, dairy"], {"peanut", "dairy"}, set()),
    (["treenuts", "Gluten-Free"], {"tree_nut", "gluten"}, set()), (["peanut butter"], {"peanut"}, set()),
    (["lactose intolerant", "shrimps", "tofu"], {"dairy", "shellfish", "soy"}, set()),
    (["fish allergy", "花生"], set(), {"fish", "花生"}),  # unknown words are kept, never dropped
    (["eggplant", "coconut"], set(), {"eggplant", "coconut"}), (["none", "-", ""], set(), set()),
])
def test_allergen_words(words, tracked, untracked):
    assert read_allergens(words) == (tracked, untracked)


@pytest.mark.parametrize("text,expected", [("biryani for two", "English"), ("mujhe biryani chahiye", "Hinglish"),
                                           ("कुछ तीखा", "Hindi in Devanagari script"), ("chow mein, main course", "English")])
def test_reply_language(text, expected):
    assert language(text) == expected
    assert language("300", earlier=text) == expected
