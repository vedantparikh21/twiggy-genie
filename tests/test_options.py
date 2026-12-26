"""What is there, what is not, and in which language: the voice test of 26 December, turned into tests."""
import json

import pytest

from app import agent, options, search, wish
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
    "यार मेरा कोई बॉयफ्रेंड नहीं है मुझे कुछ आप ही कुछ आईडिया बता दो", "क्या क्या मिलेगा", "मुझे कुछ पीने का मन है", "a cold coffee please", "options in south indian?",
    "a masala chai please", "मसाला चाय", "gulab ka sharbat", "a chocolate shake please", "fruit juice", "butter milk please", "एक पानी", "mujhe pizza chahiye", "a paneer pizza please",
    "any veg options?", "3 options please", "koi doosra option hai?", "मुझे पिज्जा चाहिए", "मुझे एक कोक चाहिए", "ek burger lao na",
    "mujhe kuch peene ka mann hai, kya options hai", "मुझे प्यास लगी है, जूस मिलेगा?", "I am thirsty, do you have any juice?"])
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
    "remind me when khichdi is available", "Order from Dosa Junction 7", "yes", "a dosa and a coffee", "is it spicy?", "what options do I have to change my address",
    # a dish or cuisine they do not want
    "dosa ke alawa kya options hai", "no coffee, what else is there",
    # more than the unsold thing
    "एक पाव भाजी और एक चाय", "मुझे चाय और रसमलाई चाहिए", "biriyani and coke", "panipuri aur chai", "golgappe aur chai", "idly and coffee", "मुझे चाय और कढ़ी चाहिए",
    "something spicy under 300 and a coke", "kuch teekha aur chai", "dinner for two under 500 with drinks", "order me lunch with a coke",
    "pizza nahi hai to kuch teekha de do", "ok forget the pizza, get me something spicy",
    # comparing with the cart, or a clear order
    "any cheaper dosa options?", "any less spicy option?", "recommend and order a biryani", "suggest a biryani and order it", "what are the delivery options?",
    # choosing from what was shown, or asking about it
    "yes add the one you recommended", "दूसरा ऑप्शन दे दो", "tell me more about the first option", "jo aapne suggest kiya tha wahi order kar do", "get me whatever you recommend",
    "any option is fine, you choose", "do these options contain nuts?", "add the second of those options", "I'll take the cheapest one from the options", "add any dosa from the menu",
    # an order in the same message
    "make it two, what else is there", "add 2 pav bhaji and show me more options", "no more options, just order the dosa", "masala dosa chai",
    # the order itself
    "what else is in my order?", "meri order mein kya kya hai", "मेरे ऑर्डर में क्या क्या है", "maine kya kya order kiya", "dosa mein kya kya hota hai",
    "swap the dosa for a pizza"])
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
    events = genie("a quesadilla please", [("search_restaurants", {"query": "quesadilla"})], [DOSA := ("add_to_cart", {"dish_id": "D0001"})],
                   "No kitchen in the city makes that. Would you like a Mysore Masala Dosa instead?")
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


@pytest.fixture
def chef(make_user):
    return make_user(diet="nonveg", city="Bengaluru")


def names(found):
    return [d["name"].split(" (")[0] for g in found[1] for d in g["dishes"]]


@pytest.mark.parametrize("text", ["any veg options?", "veg chinese options", "show me veg biryani options"])
def test_veg_options_are_veg_for_everyone(chef, text):
    found = options.answer(chef, text, wish.read(text), "English")
    assert found is None or all(d["veg_type"] == "veg" for g in found[1] for d in g["dishes"])
    assert found or "biryani" in text


def test_food_from_elsewhere_is_named_and_the_closest_dishes_shown(chef):
    text = "a paneer pizza please"
    said_, _ = found = options.answer(chef, text, wish.read(text), "English")
    assert "No kitchen in Bengaluru makes pizza" in said_ and "Paneer" in names(found)[0]


def test_an_untracked_allergy_never_gets_a_bare_list(genie):  # noqa: F811
    genie("I can't eat sesame, what options do I have?", "Our menus do not track sesame, sorry.")
    assert genie.script.seen  # Genie answers, and it knows about the allergy


@pytest.mark.parametrize("text,plates", [("3 options please", 1), ("I want 2 more options", 1), ("2 people ke liye options batao, 500 ke andar", 2), ("two dosas", 2)])
def test_a_count_of_options_is_no_count_of_plates(text, plates):
    assert options.plates(text) == plates


def test_cards_for_two_fit_the_budget_for_two(genie):  # noqa: F811
    events = genie("2 people ke liye options batao, 500 ke andar")
    assert cards(events) and all(d["price"] * 2 <= 500 for d in cards(events))
    assert receipts(genie(f"pick {cards(events)[0]['dish_id']} x 2")) == ["ready"]


@pytest.mark.parametrize("asked,denied,dish,substitute", [
    ("a masala chai please", "", "Mysore Masala Dosa", True), ("butter milk", "", "Paneer Butter Masala", True), ("a chicken burger", "", "Chicken Kathi Roll", True),
    ("a pizza please", "", "Masala Dosa", True), ("prawn curry", "prawn curry", "Masala Dosa", True), ("sushi or pizza", "sushi", "Gulab Jamun", True),
    ("ras malai please", "ras malai", "Rasmalai", False), ("one idly please", "idly", "Idli Sambar", False), ("panipuri please", "panipuri", "Pani Puri", False),
    ("get me golgappa", "golgappa", "Pani Puri", False), ("masala dosa idli", "masala dosa idli", "Masala Dosa", False),
    ("ek masala dosa ek gulab jamun", "masala dosa gulab jamun", "Gulab Jamun", False), ("masala dosa chai", "", "Masala Dosa", False), ("a dosa and a coffee", "", "Masala Dosa", False),
    ("a pizza, or whatever is closest to it", "pizza", "Masala Dosa", False), ("pizza or anything else you like", "pizza", "Masala Dosa", False),
    ("मुझे ढोकला चाहिए", "dhokla", "Masala Dosa", True), ("something spicy under 300 and a coke", "", "Masala Dosa", False), ("kuch teekha aur chai", "chai", "Kadai Paneer", False),
    ("something high protein please", "high protein", "Masala Dosa", False), ("comfort food please", "comfort", "Dal Makhani", False), ("a spicy quesadilla", "spicy quesadilla", "Kadai Paneer", True),
    ("chicken biryani for two", "chicken biryani", "Butter Chicken", True), ("10 paneer biryanis for the office", "paneer biryani", "Kadai Paneer", True),
    ("egg fried rice please", "egg fried rice", "Jeera Rice", True), ("kadai panner for the office", "kadai panner", "Kadai Paneer", False), ("masla dosa", "masla", "Masala Dosa", False),
    ("something chinese but healthy", "chinese healthy", "Veg Manchurian", False), ("something spicy under 300", "", "Masala Dosa", False), ("a dessert under 5", "dessert", "Masala Dosa", True)])
def test_what_counts_as_a_substitute(chef, asked, denied, dish, substitute):
    dish = next(d for d in catalog().dishes.values() if d.name.split(" (")[0] == dish
                and catalog().restaurants[d.restaurant_id].cuisine != ("" if "chinese" not in asked else "Healthy"))
    assert options.is_substitute(chef, asked, set(denied.split()), dish.id) is substitute


def test_a_swap_for_something_not_sold_keeps_the_cart(genie):  # noqa: F811
    genie("a dosa please", [("add_to_cart", {"dish_id": "D0001"})], "Say yes to order.")
    events = genie("swap the dosa for a pizza", [("add_to_cart", {"dish_id": "D0011"}), ("add_to_cart", {"dish_id": "D0001", "quantity": 0, "mode": "set"})],
                   "No kitchen here makes pizza. Would you like idli sambar instead?")
    assert [x["dish_id"] for x in genie.cart()["lines"]] == ["D0001"] and cards(events)[0]["dish_id"] == "D0011"


def test_a_receipt_follows_even_when_the_last_add_was_a_substitute(genie):  # noqa: F811
    events = genie("a pizza and a masala dosa", [("add_to_cart", {"dish_id": "D0001"}), ("add_to_cart", {"dish_id": "D0011"})], "Added the dosa. Say yes to order.")
    assert [x["dish_id"] for x in genie.cart()["lines"]] == ["D0001"] and receipts(events) == ["ready"]


def test_remove_this_and_get_that_from_another_kitchen(genie):  # noqa: F811
    """The model adds first, is refused, removes the old dish, and says it is all done."""
    genie("a dosa please", [("add_to_cart", {"dish_id": "D0001"})], "Say yes to order.")
    other = next(d["dish_id"] for d in cards(genie("aur kya options hai")) if d["restaurant_name"] != genie.cart()["restaurant_name"])
    name = catalog().dishes[other].name.split(" (")[0]
    events = genie(f"isko hata do aur {name.lower()} kar do", [("add_to_cart", {"dish_id": other})], [("add_to_cart", {"dish_id": "D0001", "quantity": 0, "mode": "set"})],
                   f"{name} add kar diya hai. Order karne ke liye haan boliye.")
    assert [(x["dish_id"], x["quantity"]) for x in genie.cart()["lines"]] == [(other, 1)] and receipts(events)[-1] == "ready"


def test_the_correction_comes_even_when_no_model_will_add_the_dish(genie, monkeypatch):  # noqa: F811
    steps = iter(["No kitchen makes that. I picked Masala Dosa instead. Say yes to order."])

    async def stream(messages, tools, must_act=False):
        text = next(steps, None)
        if text is None:
            raise agent.llm.NoModelAvailable("all resting")
        yield text
        yield agent.llm.Reply(text=text, model="fake")
    monkeypatch.setattr(agent.llm, "stream", stream)
    events = genie("a dosa like my mother makes")
    assert "Your cart is empty" in said(events) and "Masala Dosa" in cards(events)[0]["name"]


def test_no_yes_is_asked_for_an_empty_cart(genie):  # noqa: F811
    events = genie("I feel like eating", "Our best is Masala Dosa. Order karne ke liye haan boliye.")
    assert "Your cart is empty" in said(events) and "Masala Dosa" in cards(events)[0]["name"]  # one tap away


@pytest.mark.parametrize("text,answer", [("hi", "Hello! Tell me what you crave. Then just say yes to order."), ("thank you", "I picked the dosa because it is top rated. Enjoy!")])
def test_small_talk_gets_no_correction(genie, text, answer):  # noqa: F811
    assert said(genie(text, answer)) == answer


@pytest.mark.parametrize("text", ["pizza nahi hai to kuch teekha de do", "ok forget the pizza, get me something spicy"])
def test_moving_on_from_the_unsold_thing(genie, text):  # noqa: F811
    genie("pizza chahiye")
    assert receipts(genie(text, [("search_restaurants", {"min_spice": 3})], [("add_to_cart", {"dish_id": "D0001"})], "Say yes to order.")) == ["ready"]


@pytest.mark.parametrize("text,never", [("paneer nahi, aur kya option hai", "Paneer"), ("anything but paneer, what options are there", "Paneer"),
                                        ("डोसा नहीं चाहिए और कोई ऑप्शन बताओ", "Dosa"), ("no paneer, what else do you have", "Paneer")])
def test_options_without_what_they_do_not_want(genie, text, never):  # noqa: F811
    shown = cards(genie(text))
    assert len(shown) >= 4 and not any(never in d["name"] for d in shown)


def test_a_refused_swap_keeps_the_old_cart(genie):  # noqa: F811
    shown = cards(genie("what is available?"))
    dairy = next(d for d in shown if "dairy" in d["allergens"])
    first = next(d for d in shown if d["restaurant_name"] != dairy["restaurant_name"] and "dairy" not in d["allergens"])
    genie(f"pick {first['dish_id']} x 1")
    genie("I am allergic to dairy", "Noted.")
    genie(f"pick {dairy['dish_id']} x 1")
    genie("yes")
    assert [x["dish_id"] for x in genie.cart()["lines"]] == [first["dish_id"]]


def test_what_the_search_found_becomes_cards(genie):  # noqa: F811
    events = genie("kuch dosa jaisa, sasta", [("search_restaurants", {"query": "dosa"})], "Dosa hai. Kaunsa chahiye?")
    assert cards(events) and all("Dosa" in d["name"] for d in cards(events))


def test_a_tap_is_answered_in_the_language_of_the_chat(genie):  # noqa: F811
    d = cards(genie("aur kya kya options hai"))[0]
    assert "add ho gaya" in said(genie(f"pick {d['dish_id']} x 1"))


@pytest.mark.parametrize("text", ["one batata vada please", "I am Abhi, what can I get right now?", "my friend Meri wants cake"])
def test_english_with_an_indian_name_or_dish_is_english(text):
    assert wish.language(text, "") == "English"


def test_results_say_which_city_they_are_for(make_user):
    """Cursor had seen Pune earlier in the chat. After a new token for Mumbai it still said that the results were from Pune."""
    user = make_user(city="Mumbai", diet="jain")
    for query in ("khichdi", "pizza", "Spice House 7"):
        assert search.search(user, query=query).city == "Mumbai"
    assert search.menu(user, "Dosa Point 38").city == "Mumbai"
