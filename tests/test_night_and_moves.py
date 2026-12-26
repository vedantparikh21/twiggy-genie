"""Every kitchen asleep, and a user who moves to another city."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import accounts, agent, api, geo, moves, night, options, orders, search, wish
from app.catalog import catalog
from app.main import create_app


def at(monkeypatch, hour):
    monkeypatch.setattr(geo, "clock_for", lambda user: datetime.now(geo.IST).replace(hour=hour, minute=0))


@pytest.fixture
def chat(monkeypatch):
    at(monkeypatch, 13)
    api._hits.clear()
    with TestClient(create_app()) as client:
        client.post("/api/signup", json={"email": f"m{datetime.now().timestamp()}@example.com", "password": "correct-horse",
                                         "profile": {"diet": "nonveg", "city": "Mumbai", "address": "12 MG Road", "budget": 5000}})
        client.say = lambda text: client.post("/api/chat", json={"text": text}).text
        client.cart = lambda: client.get("/api/cart").json()
        client.move = lambda city="Pune", **more: client.put("/api/profile", json={
            "diet": "nonveg", "city": city, "address": "12 MG Road", "budget": 5000} | more).json()
        yield client


def city_of(dish_id):
    return catalog().restaurants[catalog().dishes[dish_id].restaurant_id].city


@pytest.mark.parametrize("hour,text,has", [
    (3, "I want khichdi", ["only one awake", "khichdi craving", "10 AM"]), (9, "I'm hungry", ["before the chefs", "10 AM"]),
    (3, "kuch spicy chahiye", ["Itni raat", "10 AM"]), (3, "मुझे डोसा चाहिए", ["रात", "10 AM"])])
def test_a_playful_line_when_every_kitchen_is_asleep(make_user, monkeypatch, hour, text, has):
    at(monkeypatch, hour)
    said = night.answer(make_user(diet="nonveg", city="Mumbai"), text, wish.read(text), wish.language(text))
    assert all(x in said for x in has) and len(said) < 220


@pytest.mark.parametrize("text", [
    "track my order", "cancel my order", "is khichdi spicy?", "order from Spice House 7", "thanks", "mera order kab aayega", "when will my food arrive",
    "मेरा ऑर्डर कैंसल करो", "dosa nahi chahiye", "I don't want the vada pav", "drop the vada pav", "make it two vada pav", "I am vegetarian",
    "I am allergic to peanuts", "I am not hungry", "thanks, the dosa was great", "kuch nahi", "anything but chinese", "no chinese please, I am hungry",
    "kuch meetha", "khichdi from Dosa Junction 98"])  # no dessert kitchen in Mumbai, and no khichdi at that one
def test_the_line_is_only_for_a_wish_it_can_answer(make_user, monkeypatch, text):
    at(monkeypatch, 3)
    assert night.answer(make_user(diet="nonveg", city="Mumbai"), text, wish.read(text), wish.language(text)) is None


def test_the_named_kitchen_really_sells_the_dish_and_opens_then(make_user, monkeypatch):
    at(monkeypatch, 3)
    for city in catalog().city_centres:
        user = make_user(diet="veg", allergens=["peanut"], city=city)
        for dish in ("dosa", "khichdi", "biryani", "paneer tikka", "dal makhani"):
            said = night.answer(user, dish, wish.read(dish), "English")
            if said:
                assert dish in said
                place = next(r for r in catalog().restaurants.values() if f": {r.name} wakes up at {geo.opening_time(r)}," in said)
                at(monkeypatch, int(place.open_hours[:2]))
                assert any(h.restaurant_id == place.id for h in search.search(user, query=f"{dish} {place.name.lower()}").results)
                at(monkeypatch, 3)


def test_the_kitchen_suits_the_whole_wish(make_user, monkeypatch):
    at(monkeypatch, 3)
    for city in catalog().city_centres:
        user = make_user(diet="jain", city=city)
        if said := night.answer(user, "kuch spicy chahiye", wish.read("kuch spicy chahiye"), "English"):
            place = next(r for r in catalog().restaurants.values() if f": {r.name} wakes up" in said)
            assert any(d.spice_level >= 3 and d.jain_friendly for d in catalog().menus[place.id])


def test_a_wish_for_meat_names_a_kitchen_that_has_some(make_user, monkeypatch):
    at(monkeypatch, 3)
    said = night.answer(make_user(diet="nonveg", city="Pune"), "I want non veg food", wish.read("I want non veg food"), "English")
    place = next(r for r in catalog().restaurants.values() if f": {r.name} wakes up" in said)
    assert any(d.veg_type == "nonveg" for d in catalog().menus[place.id])


def test_no_line_while_something_is_open(make_user, monkeypatch):
    at(monkeypatch, 13)
    assert night.answer(make_user(city="Mumbai"), "I'm hungry", wish.read("I'm hungry"), "English") is None


def test_at_night_genie_offers_a_ping_and_keeps_the_allergy(chat, monkeypatch):
    at(monkeypatch, 3)
    said = chat.say("I want khichdi, I am allergic to peanuts")
    assert "only one awake" in said and "offer_reminder" in said
    assert chat.cart()["applied_rules"]["excluded_allergens"] == ["peanut"]


@pytest.mark.parametrize("text", ["khichdi under 60", "I want khichdi, I am allergic to sesame", "I want khichdi, I am allergic to peanut and fish"])
def test_no_kitchen_is_promised_that_breaks_a_limit_or_hides_an_unknown_allergy(chat, monkeypatch, text):
    at(monkeypatch, 3)
    assert "only one awake" not in chat.say(text)


def test_a_new_city_offers_the_same_dish_and_asks_first(chat):
    chat.say("two vada pav under 1000, no eggs")
    assert [x["quantity"] for x in chat.cart()["lines"]] == [2]
    moved = chat.move()["moved"]
    assert "the same: 2 x Vada Pav" in moved["text"] and moved["offer"] and chat.cart()["lines"] == []
    rules = chat.cart()["applied_rules"]  # the food stayed, the wish came along
    assert (rules["max_total"], rules["excluded_allergens"]) == (1000, ["egg"])
    said = chat.say("yes")
    assert '"type": "receipt"' in said and '"type": "order"' not in said  # a yes to the offer orders nothing
    assert [(city_of(x["dish_id"]), x["quantity"]) for x in chat.cart()["lines"]] == [("Pune", 2)]
    assert '"type": "order"' in chat.say("yes")
    assert "Pune" in chat.get("/api/orders").json()[0]["delivery_address"]


def test_the_wish_survives_two_moves(chat):
    chat.say("two vada pav"), chat.move("Pune")
    assert "2 x Vada Pav" in chat.move("Delhi")["moved"]["text"]
    chat.say("yes")
    assert [(city_of(x["dish_id"]), x["quantity"]) for x in chat.cart()["lines"]] == [("Delhi", 2)]


def test_a_diet_said_for_an_order_holds_for_its_offer(chat):
    chat.move("Bengaluru")
    chat.say("I am jain, one medu vada"), chat.say("yes")  # placing it clears the diet from the contract
    assert "Vada Pav" not in chat.move("Delhi")["moved"]["text"]
    chat.move("Hyderabad"), chat.say("yes")  # taking one offer on the way does not loosen the next
    assert "Vada Pav" not in chat.move("Delhi")["moved"]["text"]


def test_a_kitchen_that_can_do_part_of_it_is_offered(chat, monkeypatch):
    at(monkeypatch, 20)
    chat.move("Pune")
    for dish, quantity in (("D2507", 3), ("D2514", 2)):
        chat.post("/api/cart/items", json={"dish_id": dish, "quantity": quantity}).raise_for_status()
    chat.say("keep it under 632 rupees")
    moved = chat.move("Mumbai")["moved"]
    assert moved["offer"] and "No match there within your rules for" in moved["text"]
    chat.say("yes")
    assert 0 < chat.cart()["total"] <= 632


def test_two_dishes_with_one_match_are_added_up(chat):
    chat.move("Chennai")
    for dish, quantity in (("D0276", 1), ("D0278", 2)):
        chat.post("/api/cart/items", json={"dish_id": dish, "quantity": quantity}).raise_for_status()
    text = chat.move("Delhi")["moved"]["text"]
    chat.say("yes")
    cart = chat.cart()
    assert sum(x["quantity"] for x in cart["lines"]) == 3 and f"Rs {cart['total']} " in text


def test_a_price_limit_finds_the_cheaper_size(chat, monkeypatch):
    at(monkeypatch, 20)
    chat.post("/api/cart/items", json={"dish_id": "D1992"}).raise_for_status()
    chat.say("keep it under 589 rupees")
    assert "the same: 1 x Veg Thali" in chat.move("Delhi")["moved"]["text"]


def test_moving_back_does_not_offer_a_running_order_again(chat):
    chat.say("vada pav"), chat.say("yes"), chat.move("Pune")
    assert not chat.move("Mumbai")["moved"]["offer"]


def test_something_similar_is_called_similar(chat):
    chat.say("paneer biryani")
    text = chat.move("Delhi")["moved"]["text"]
    assert "something similar" in text and "in place of Paneer Biryani" in text


@pytest.mark.parametrize("reply", ["no thanks", "confirm this receipt"])
def test_an_offer_is_not_taken_without_a_yes(chat, reply):
    chat.say("vada pav"), chat.move(), chat.say(reply)
    assert chat.cart()["lines"] == []
    assert "no longer current" in chat.say("bring my cart here") and chat.cart()["lines"] == []


def test_an_old_receipt_cannot_order_after_a_move(chat):
    assert '"status": "ready"' in chat.say("vada pav")
    chat.move(), chat.move("Mumbai")
    chat.say("confirm this receipt")
    assert chat.get("/api/orders").json() == []


def test_a_placed_order_goes_on_to_its_own_address(chat):
    chat.say("vada pav"), chat.say("yes")
    order = chat.get("/api/orders").json()[0]
    moved = chat.move()["moved"]
    assert "still going to 12 MG Road, Mumbai" in moved["text"] and [x["order_id"] for x in moved["can_cancel"]] == [order["order_id"]]
    after = chat.get("/api/orders").json()[0]
    assert (after["status"], after["delivery_address"]) == (order["status"], "12 MG Road, Mumbai")
    assert "Vada Pav" in moved["text"] and moved["offer"]


def test_the_old_street_does_not_come_along(chat):
    assert chat.move()["address"] == ""
    assert chat.move("Pune", address="FC Road")["address"] == "FC Road"
    assert chat.put("/api/profile", json={"city": "Pune", "address": "Bandra, Bombay"}).status_code == 422
    assert chat.put("/api/profile", json={"city": "Pune", "address": "Mumbai Highway, Pune"}).status_code == 200


def test_pings_that_can_never_come_are_dropped(chat, monkeypatch):
    at(monkeypatch, 8)
    chat.say("remind me when khichdi is available")
    assert "stopped watching for khichdi" in chat.move("Bengaluru")["moved"]["text"]
    assert chat.post("/api/reminders/check").json()["waiting"] == []


def test_every_offer_keeps_the_new_users_rules(make_user, monkeypatch):
    at(monkeypatch, 13)
    cat, cities = catalog(), sorted(catalog().city_centres)
    for diet, allergens in (("veg", ["dairy"]), ("jain", []), ("nonveg", ["egg", "gluten"])):
        for i, city in enumerate(cities):
            user = make_user(diet=diet, allergens=allergens, city=city, budget=5000)
            for hit in search.search(user, limit=3).results:
                orders.add_to_cart(user, hit.dishes[0].dish_id, 2, replace_cart=True)
                cart = orders.view_cart(user)
                new = accounts.update_profile(user.id, accounts.Profile(diet=diet, allergens=allergens, city=cities[(i + 1) % 6]))
                moves.moved(user, new, cart)
                for x in (agent.load_chat(new)["pending"] or {}).get("offer", []):
                    assert city_of(x["dish_id"]) == new.city
                    orders.add_to_cart(new, x["dish_id"], x["quantity"])  # raises if closed, unsafe or from two kitchens
                accounts.update_profile(user.id, accounts.Profile(diet=diet, allergens=allergens, city=city))
                orders.clear_cart(user)


@pytest.mark.parametrize("hour,minute", [(1, 59), (2, 0), (9, 59), (10, 0), (17, 59), (18, 0), (22, 59), (23, 0), (0, 0)])
def test_every_door_agrees_on_what_is_open(make_user, monkeypatch, hour, minute):
    """The minutes around opening and closing: search, the option cards, the first screen and the night line all say the same."""
    now = hour * 60 + minute
    monkeypatch.setattr(geo, "clock_for", lambda user: datetime(2026, 12, 26, hour, minute, tzinfo=geo.IST))
    for city in catalog().city_centres:
        user = make_user(diet="nonveg", city=city)
        is_open = {r.id for r in catalog().restaurants.values() if r.city == city and r.is_open
                   and (600 <= now < 1380 if r.open_hours == "10:00-23:00" else now >= 1080 or now < 120)}
        found = {r.restaurant_id for r in search.search(user, limit=10).results}
        cards, shelf = options.answer(user, "what can I get?", wish.Wish(), "English"), options.shelf(user)
        assert found <= is_open and bool(found) == bool(cards[1]) == bool(shelf["tiles"]) == bool(is_open)
        assert bool(night.answer(user, "I am hungry", wish.Wish(), "English")) == (not is_open)
        assert ("closed" in shelf["title"]) == (not is_open)


def test_a_kitchen_that_closes_before_the_yes_takes_no_order(make_user, monkeypatch):
    clock = [datetime(2026, 12, 26, 22, 58, tzinfo=geo.IST)]
    monkeypatch.setattr(geo, "clock_for", lambda user: clock[0])
    user = make_user(diet="nonveg", city="Pune")
    dish = next(d for r in search.search(user, limit=10).results for d in r.dishes if catalog().restaurants[r.restaurant_id].open_hours == "10:00-23:00")
    orders.add_to_cart(user, dish.dish_id)
    receipt = orders.preview_order(user)
    clock[0] = clock[0].replace(hour=23, minute=0)
    with pytest.raises(orders.Refusal):
        orders.place_order(user, receipt.confirmation_id)


def test_the_first_screen_suits_the_hour(make_user, monkeypatch):
    user = make_user(diet="nonveg", city="Mumbai")
    leads = {}
    for hour in (11, 13, 17, 20, 23, 1):
        at(monkeypatch, hour)
        shelf = options.shelf(user)
        leads[hour] = (shelf["title"].split("!")[0].split("?")[0], shelf["tiles"][0]["cuisine"])
    assert leads == {11: ("Good morning", "South Indian"), 13: ("Lunch time", "Biryani"), 17: ("Snack time", "Street Food"),
                     20: ("Dinner time", "Biryani"), 23: ("Midnight craving", "Street Food"), 1: ("Midnight craving", "Street Food")}
