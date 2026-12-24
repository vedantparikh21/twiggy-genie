"""The wish reader is plain code, so it can be tested phrase by phrase."""
import time

import pytest

from app.guard import read_allergens
from app.wish import asks_only_to_order, claims_an_order, is_yes, language, orders_by_name, read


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
    # Second review: other ways to name an allergy.
    ("mujhe peanut ki allergy hai, kuch meetha do", {"allergens": ["peanut"]}), ("मुझे मूंगफली की एलर्जी है", {"allergens": ["mungfali"]}),
    ("मुझे नट्स से एलर्जी है", {"allergens": ["nuts"]}), ("avoid all nuts", {"allergens": ["nuts"]}),
    ("dessert, no more peanuts please", {"allergens": ["peanuts"]}), ("please exclude all nuts", {"allergens": ["nuts"]}),
    ("I must not eat nuts", {"allergens": ["nuts"]}), ("nuts make me sick", {"allergens": ["nuts"]}),
    ("nothing with nuts in it please", {"allergens": ["nuts"]}), ("something that doesn't have dairy", {"allergens": ["dairy"]}),
    ("I dont eat fish or prawns", {"allergens": ["prawns"]}), ("I am celiac", {"allergens": ["gluten"]}),
    ("no sesame, north indian", {"allergens": ["sesame"]}), ("my kid has an allergy to eggs", {"allergens": ["eggs"]}),
    ("any allergens in the paneer tikka?", {}),
    # ...diets said together with "no chicken"
    ("I am vegetarian, no chicken please, something spicy", {"diet": "veg"}), ("veg only please", {"diet": "veg"}),
    ("I am Jain, don't give me egg or fish", {"diet": "jain", "allergens": ["egg"]}), ("no meat please", {"diet": "eggetarian"}),
    ("I'm vegetarian but eat eggs", {"diet": "eggetarian"}), ("I'm vegetarian but get a chicken biryani for my husband", {}),
    ("no chicken please", {}),
    # ...numbers next to a limit, and times that are complaints
    ("dosas for 4 under 1000", {"max_total": 1000}), ("masala dosa from Dosa Junction 7 under 200", {"max_total": 200}),
    ("spicy food within 30 to 40 min", {"max_eta_minutes": 40}), ("300 ke andar 2 biryani", {"max_total": 300}),
    ("₹300 max 2 rotis", {"max_total": 300}), ("300 max 30 min", {"max_total": 300, "max_eta_minutes": 30}),
    ("why is it taking 45 minutes?", {}), ("45 minutes is too long", {}), ("I'll be home in 30 minutes, order then", {}),
    # Third look: negations the fixes above got wrong.
    ("I don't eat non veg, biryani please", {"diet": "eggetarian"}), ("main non veg nahi khata, biryani chahiye", {"diet": "eggetarian"}),
    ("मैं नॉनवेज नहीं खाता, बिरयानी चाहिए", {"diet": "eggetarian"}), ("non veg biryani please", {}),
    ("I'm vegetarian but I don't really eat eggs, biryani", {"diet": "veg", "allergens": ["eggs"]}),
    ("I am vegetarian, does the biryani contain egg?", {"diet": "veg"}), ("we are vegetarians, biryani please", {"diet": "veg"}),
    ("मुझे अंडों से एलर्जी है", {"allergens": ["anda"]}), ("मुझे दूध और अंडों से एलर्जी है", {"allergens": ["anda", "doodh"]}),
    ("mujhe koi allergy nahi hai, egg biryani chahiye", {}), ("none of us have allergies, egg biryani please", {}),
    ("I can't eat anything with egg, biryani please", {"allergens": ["egg"]}), ("eggs will kill me", {"allergens": ["eggs"]}),
    ("I'm sensitive to egg", {"allergens": ["egg"]}), ("mujhe ande se problem hai", {"allergens": ["ande"]}),
    ("no chicken, mutton or egg please", {"allergens": ["egg"]}), ("don't send til 8pm, biryani", {}),
    ("500 max 2 biryani", {"max_total": 500}), ("running late so get me something in 20 minutes", {"max_eta_minutes": 20}),
    ("late night snack in 30 min", {"max_eta_minutes": 30}), ("can I get a dosa in 30 minutes?", {"max_eta_minutes": 30}),
])
def test_limits_are_read_from_plain_text(text, expected):
    assert read(text).clauses() == expected


@pytest.mark.parametrize("text,quantity", [("make it two", 2), ("chicken biryani for two", 2),
                                           ("order 10 paneer biryanis", 10), ("ready in 30 minutes", None),
                                           ("do dosa", 2), ("do you have dosa", None)])
def test_quantity(text, quantity):
    assert read(text).quantity == quantity


@pytest.mark.parametrize("text", ["yes", "Yes please!", "haan ji", "ok, place the order", "theek hai", "confirm", "yes sir", "go for it",
                                  "yes pls", "confirm order", "हाँ", "जी हाँ", "जी", "yes I confirm", "order it now",
                                  "yes, go ahead and place the order", "haan mangwa do", "yes I approve", "perfect, place the order"])
def test_a_plain_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", ["yes but make it two", "yes?", "no", "not yes", "yes and add raita", "please", "",
                                  "ok wait", "हाँ लेकिन दो", "ha ha ha", "perfect", "yes and",
                                  "not now", "order raita", "order it later"])
def test_not_consent(text):
    assert not is_yes(text)


@pytest.mark.parametrize("text", ["no peanuts" + " ," * 290 + " x", "egg, " * 119, "soy , , " * 74,
                                  "confirm kar do " * 39 + "x", "allergic " * 60, "1," * 300,
                                  "no any " * 85, "don't eat meat and " * 30, "1 under " * 70, "nuts and " * 66])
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


@pytest.mark.parametrize("said,about_the_order", [
    ("Say yes to order.", True), ("Shall I go ahead with this order?", True), ("Here you go.", True),
    ("Kya aap ise order karna chahenge?", True), ("Shall I raise your limit for this order?", True),
    ("Shall I also add a filter coffee?", False), ("Shall I go ahead and swap it for a milder one?", False),
    ("Shall I order a raita with that?", False), ("Let me know if you'd like a coffee too.", False),
    ("क्या मैं कॉफी भी ऑर्डर करूँ?", False), ("Is that okay?", False),
    ("ऑर्डर करने के लिए हाँ कहें।", True), ("Shall I proceed with this order?", True), ("Order karne ke liye haan boliye.", True), ("Do you approve this order?", True),
    ("Would you like to order filter coffee with it?", False), ("Kya aap coffee order karna chahenge?", False),
    ("Say yes to add a filter coffee.", False), ("Agar aap chahein to sasta wala dhoondh doon.", False),
    ("Coffee chahiye to haan boliye.", False), ("Shall I cancel this order?", False), ("Would you like to order 2?", False),
    ("Shall I place the order, or would you like to change anything?", False)])
def test_what_a_yes_would_answer(said, about_the_order):
    assert asks_only_to_order(said) == about_the_order


def test_only_naming_the_order_overrides_another_question():
    assert orders_by_name("yes, place the order") and orders_by_name("confirm my order")
    assert not any(map(orders_by_name, ("yes", "go ahead", "yes, order it", "place the order?")))


@pytest.mark.parametrize("said,claim", [
    ("Your order has been confirmed", True), ("Aapka order place ho gaya hai", True), ("आपका ऑर्डर हो गया है", True),
    ("I've placed the order for you, enjoy!", True), ("Once the order is placed I will tell you", False),
    ("Your order is placed and will arrive in 37 minutes!", True), ("I have ordered the dosa for you!", True),
    ("You can cancel until it is on the way.", False), ("Your order isn't placed yet.", False),
    ("Your order is not placed yet", False), ("Say yes to place the order.", False)])
def test_claims_of_a_placed_order(said, claim):
    assert claims_an_order(said) == claim


@pytest.mark.parametrize("text", ["teekha nahi chahiye, paneer", "तीखा नहीं चाहिए, पनीर दो", "I don't want spicy, chicken please", "nothing spicy"])
def test_not_spicy_is_never_read_as_spicy(text):
    assert (read(text).min_spice, read(text).max_spice) == (None, 2)
