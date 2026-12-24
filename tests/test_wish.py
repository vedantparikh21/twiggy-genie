"""The wish reader is plain code, so it can be tested phrase by phrase."""
import pytest

from app.wish import is_yes, read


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
])
def test_limits_are_read_from_plain_text(text, expected):
    assert read(text).clauses() == expected


@pytest.mark.parametrize("text,quantity", [("make it two", 2), ("chicken biryani for two", 2),
                                           ("order 10 paneer biryanis", 10), ("ready in 30 minutes", None)])
def test_quantity(text, quantity):
    assert read(text).quantity == quantity


@pytest.mark.parametrize("text", ["yes", "Yes please!", "haan ji", "ok, place the order", "theek hai", "confirm"])
def test_a_plain_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", ["yes but make it two", "yes?", "no", "not yes", "yes and add raita", "please", ""])
def test_not_consent(text):
    assert not is_yes(text)
