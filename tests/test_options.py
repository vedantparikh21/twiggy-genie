"""What is there, what is not, and in which language: the voice test of 26 December, turned into tests."""
import json

import pytest

from app import options, wish
from app.catalog import catalog
from app.hindi import has_devanagari, romanise
from tests.test_genie import client, genie, receipts, said  # noqa: F401  (fixtures)

PINEAPPLE = "Ananas ka sharbat Achcha Rahega vah vah kar dijiye"


def cards(events):
    return [d for e in events if e["type"] == "options" for g in e["groups"] for d in g["dishes"]]


@pytest.mark.parametrize("text", [
    "aur kya-kya options hai", "any other options?", "what is available?", "what do you have", "show me the menu", "koi aur option hai kya",
    "what can I eat", "kuch suggest karo", "mujhe kuch peene ka mann hai", PINEAPPLE, "are yaar I told for fresh juice in Ananas",
    "han mil jao abhi Kuchh Peene Ka ichcha To Hai To Kuchh Kuchh Bhi aapki taraf se koi preference Bata dijiye",
    "यार मेरा कोई बॉयफ्रेंड नहीं है मुझे कुछ आप ही कुछ आईडिया बता दो", "क्या क्या मिलेगा", "मुझे कुछ पीने का मन है", "a cold coffee please", "options in south indian?"])
def test_what_is_there_is_answered_from_the_menus(genie, text):  # noqa: F811
    events = genie(text)
    shown = cards(events)
    assert events[-1]["model"] == "rules" and len(shown) >= 2 and receipts(events) == [] and genie.cart()["lines"] == []
    for d in shown:  # real, open, in this city, and safe for this veg, peanut-allergic user
        dish = catalog().dishes[d["dish_id"]]
        place = catalog().restaurants[dish.restaurant_id]
        assert place.city == "Bengaluru" and place.is_open and dish.veg_type == "veg" and "peanut" not in dish.allergens
    assert len({d["name"].split(" (")[0] for d in shown}) == len(shown)


@pytest.mark.parametrize("text", [
    "something nice", "order from Spice House 7, whatever they recommend", "a masala dosa", "cancel my order", "make it two", "where is my order",
    "what is in my cart?", "why is this not available", "I am allergic to coffee", "swap the paneer for something less spicy", "pani puri please",
    "remind me when khichdi is available", "Order from Dosa Junction 7", "yes", "a dosa and a coffee", "is it spicy?", "what options do I have to change my address"])
def test_other_messages_are_left_to_genie(make_user, text):
    assert options.answer(make_user(city="Bengaluru"), text, wish.read(text), "English") is None


def test_every_sample_wish_is_left_to_genie(make_user):
    for intent in json.load(open("data/intents.json", encoding="utf-8")):
        assert options.answer(make_user(city=intent["profile"]["city"]), intent["text"], wish.read(intent["text"]), "English") is None


def test_drinks_are_never_promised(genie):  # noqa: F811
    assert "No kitchen in Bengaluru sells drinks" in said(genie("a mango juice"))
    fixed = said(genie("I feel warm today", "Try a cold lassi or a fresh orange juice!"))
    assert "no kitchen here sells drinks" in fixed
    assert "To be clear" not in said(genie("I feel warm today", "Sorry, no kitchen here has juice."))


def test_options_keep_the_limits_and_change_when_asked_again(genie):  # noqa: F811
    first = cards(genie("what do you have under 200?"))
    assert first and all(d["price"] <= 200 for d in first)
    again = cards(genie("aur kya options hai"))
    assert not {d["name"].split(" (")[0] for d in first} & {d["name"].split(" (")[0] for d in again}


def test_a_tap_on_a_card_adds_it_and_a_yes_orders_it(genie):  # noqa: F811
    d = cards(genie("what is available?"))[0]
    events = genie(f"pick {d['dish_id']} x 1")
    assert receipts(events) == ["ready"] and genie.orders() == []
    genie("yes")
    assert [x["dish_id"] for x in genie.orders()[0]["lines"]] == [d["dish_id"]]


def test_a_tap_at_another_restaurant_asks_before_it_empties_the_cart(genie):  # noqa: F811
    first = cards(genie("what is available?"))
    other = next(d for d in first if d["restaurant_name"] != first[0]["restaurant_name"])
    genie(f"pick {first[0]['dish_id']} x 1")
    events = genie(f"pick {other['dish_id']} x 2")
    assert "one kitchen" in said(events) and [x["dish_id"] for x in genie.cart()["lines"]] == [first[0]["dish_id"]]
    assert receipts(genie("yes")) == ["ready"] and genie.orders() == []
    assert [(x["dish_id"], x["quantity"]) for x in genie.cart()["lines"]] == [(other["dish_id"], 2)]


def test_an_unsafe_card_cannot_be_forged(genie):  # noqa: F811
    peanut = next(d for d in catalog().dishes.values() if "peanut" in d.allergens and catalog().restaurants[d.restaurant_id].city == "Bengaluru")
    genie(f"pick {peanut.id} x 1")
    assert genie.cart()["lines"] == []


def test_something_else_is_shown_not_added(genie):  # noqa: F811
    """They asked for pineapple sharbat and got gulab jamun in the cart."""
    events = genie("a pizza please", [("search_restaurants", {"query": "pizza"})], [DOSA := ("add_to_cart", {"dish_id": "D0001"})],
                   "No kitchen in the city makes pizza. Would you like a Mysore Masala Dosa instead?")
    assert genie.cart()["lines"] == [] and cards(events)[0]["dish_id"] == "D0001"
    assert receipts(genie("yes", [DOSA], "Added it. Say yes to order.")) == ["ready"]


def test_what_was_asked_for_is_still_added(genie):  # noqa: F811
    search = [("search_restaurants", {"query": "sushi"})]
    assert receipts(genie("sushi or a masala dosa", search, [("add_to_cart", {"dish_id": "D0001"})], "Added. Say yes to order.")) == ["ready"]


def test_the_reply_is_written_in_the_letters_the_user_uses(genie):  # noqa: F811
    genie("मुझे डोसा चाहिए", "ज़रूर! कौन सा डोसा?")
    answer = said(genie("koi bhi chalega yaar, aap bata do", "आपके लिए मैसूर मसाला डोसा अच्छा रहेगा। ठीक है?"))
    assert not has_devanagari(answer) and "aapke liye" in answer.lower() and "masala dosa" in answer
    sent, _ = genie.script.seen[0]
    assert not any(has_devanagari(m["content"]) for m in sent)
    assert has_devanagari(said(genie("मुझे डोसा चाहिए", "ज़रूर! कौन सा डोसा?")))


@pytest.mark.parametrize("text,earlier,expected", [
    (PINEAPPLE, "", "Hinglish"), ("masala dosa", "मुझे डोसा चाहिए", "Hinglish"), ("300", "मुझे डोसा चाहिए", "Hindi in Devanagari script"),
    ("I want a cake for the car", "", "English"), ("make it two", "", "English"), ("masala dosa", "one idli please", "English")])
def test_the_language_follows_the_last_message(text, earlier, expected):
    assert wish.language(text, earlier) == expected


def test_hindi_in_english_letters():
    assert romanise("लेकिन पनीर नहीं मिल रहा, आप क्या चाहते हैं?") == "lekin paneer nahi mil raha, aap kya chaahte hain?"
