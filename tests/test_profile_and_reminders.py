"""Things the first real user stumbled over: tastes in the allergy box, and dishes that are not there."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text

from app import accounts, api, db, geo, orders, reminders, search, wish
from app.guard import read_allergens, tastes_in
from app.main import create_app


@pytest.mark.parametrize("entry,allergies,taste", [
    ("not allergy but not too spicy", set(), "not too spicy"), ("none", set(), ""), ("I'm not allergic to anything", set(), ""),
    ("mujhe koi allergy nahi hai", set(), ""), ("no allergies that I know of", set(), ""), ("mild food please", set(), "mild food please"),
    ("less oil", set(), "less oil"), ("no peanuts less spicy", {"peanut"}, "less spicy"), ("peanut allergy, less spicy", {"peanut"}, "less spicy"),
    ("I don't like spicy", set(), "i dont like spicy"), ("but too spicy", set(), "not too spicy"), ("कम तीखा", set(), "kam teekha"),
    ("no allergies except sesame", {"sesame"}, ""), ("peanut allergy, no other allergies", {"peanut"}, ""),
    # When in doubt it stays an allergy.
    ("no allergy but fish", {"fish"}, ""), ("no fish severe allergy", {"fish"}, ""), ("no dairy severe allergy", {"dairy"}, ""),
    ("I love fish but it gives me a rash", {"fish"}, ""), ("anything like fish", {"fish"}, ""), ("I don't like mushrooms", {"mushrooms"}, ""),
    ("allergic to spicy food", {"spicy"}, ""), ("allergic to extra masala", {"extra masala"}, ""), ("spicy", {"spicy"}, ""),
    ("mild peanut allergy", {"peanut"}, ""), ("I like spicy food but fish makes me sick", {"spicy fish"}, ""),
    ("extra masala gives me hives", {"extra masala"}, ""), ("severe reaction to extra masala", {"extra masala"}, ""),
    ("too much chilli gives me a rash", {"much chilli"}, ""), ("sensitive to too much chilli", {"much chilli"}, ""),
    ("can't eat spicy, severe reaction", {"spicy"}, ""), ("I am allergic to spicy food so keep it less spicy", {"spicy less spicy"}, ""),
    ("not allergic to fish", {"fish"}, ""), ("sesame", {"sesame"}, ""), ("no chilli", {"chilli"}, ""), ("chilli not too spicy", {"chilli spicy"}, ""), ("less chilli", set(), "less chilli"), ("no salt", {"salt"}, "")])
def test_a_taste_in_the_allergy_box_is_not_an_allergy(entry, allergies, taste):
    tracked, untracked = read_allergens([entry])
    assert tracked | untracked == allergies and ", ".join(tastes_in([entry])) == taste


@pytest.mark.parametrize("said", ["not too spicy", "i dont like spicy", "cant eat spicy", "avoid spicy", "not a fan of spicy", "teekha nahi",
                                  "kam teekha", "teekha kam", "zyada teekha nahi", "mild food please", "nothing too spicy", "cannot eat spicy food", "can't handle spicy",
                                  "mujhe teekha pasand nahi hai", "not really spicy", "low spicy", "avoid too spicy", "can't eat too much spicy"])
def test_not_liking_spice_is_never_read_as_liking_it(said):
    assert (wish.read(said).min_spice, wish.read(said).max_spice) == (None, 2)


@pytest.mark.parametrize("said", ["kuch spicy kam price mein", "teekha kam paise mein chahiye", "I don't hate spicy", "something spicy"])
def test_wanting_spice_is_never_read_as_not_liking_it(said):
    assert (wish.read(said).min_spice, wish.read(said).max_spice) == (3, None)


@pytest.mark.parametrize("said,allergens", [("chicken allergy", ["chicken"]), ("I have a rice allergy", ["rice"]), ("chicken se allergy hai", ["chicken"]),
                                            ("no rice allergy", []), ("chicken biryani, no allergies", [])])
def test_an_allergy_to_something_that_is_also_a_dish(said, allergens):
    assert wish.read(said).allergens == allergens


def test_a_dish_named_after_an_allergy_is_blocked_even_when_it_was_in_the_cart_first(make_user):
    user = make_user(diet="nonveg", city="Chennai", budget=5000)
    fish = next(d for h in search.search(user, query="fish fry").results for d in h.dishes)
    orders.add_to_cart(user, fish.dish_id)
    assert orders.preview_order(user, exclude_allergens=["I love fish but it gives me a rash"]).status == "blocked"


def test_a_taste_never_asks_for_approval_and_only_changes_the_order_of_results(make_user):
    user = make_user(diet="veg", allergens=["not allergy but not too spicy"], budget=5000)
    assert (user.untracked_allergens, user.taste) == ([], "not too spicy")
    dishes = [d for hit in search.search(user).results for d in hit.dishes]
    assert dishes and all(d.spice_level <= 2 for d in dishes)
    assert any(d.spice_level > 2 for hit in search.search(user, query="spicy").results for d in hit.dishes)  # today's wish wins
    orders.add_to_cart(user, dishes[0].dish_id)
    assert orders.preview_order(user).status == "ready"


def test_a_taste_does_not_overrule_cheapest(make_user):
    def cheapest(**taste):
        return min(d.price for h in search.search(make_user(city="Hyderabad", **taste), query="chicken", sort_by="price").results for d in h.dishes)
    assert cheapest(taste="not too spicy") == cheapest()


def test_an_allergy_in_the_taste_box_is_an_allergy(make_user):
    user = make_user(diet="veg", taste="allergic to peanuts and sesame, not too spicy")
    assert (user.allergens, user.untracked_allergens) == (["peanut"], ["sesame"])
    for taste, found in (("chicken allergy", ["chicken"]), ("mild, but fish makes me sick", ["fish"]), ("not allergic to nuts, mild", []), ("I love fish", [])):
        assert make_user(diet="veg", taste=taste).untracked_allergens == found, taste


def test_a_stored_allergy_is_never_read_a_second_time():
    user = accounts.create_user(accounts.Profile(allergens=["allergic to extra masala", "allergic to anything like sesame"]))
    assert orders.view_cart(user).applied_rules.unverifiable_allergens == ["extra masala", "sesame"]
    again = accounts.update_profile(user.id, accounts.Profile(allergens=user.untracked_allergens))  # pressing Save in the form
    assert again.untracked_allergens == ["extra masala", "sesame"] and again.taste == ""


def test_a_dish_on_no_menu_is_not_called_closed(make_user):
    assert search.search(make_user(diet="veg", city="Chennai"), query="khichdi").results
    note = search.search(make_user(diet="veg"), query="khichdi").notes[0]
    assert "No restaurant in Bengaluru" in note and "on its menu" in note  # not "right now", which sounds temporary


def person(**profile):
    return accounts.create_user(accounts.Profile(diet="veg", **profile))


def at(monkeypatch, hour):
    monkeypatch.setattr(geo, "clock_for", lambda user: datetime(2026, 12, 25, hour, 30))


def test_a_ping_comes_once_when_the_place_opens(monkeypatch):
    user = person(city="Mumbai")
    at(monkeypatch, 8)
    assert "opens at 10 AM" in reminders.add(user, "khichdi")[0]
    waiting = reminders.check(user)
    assert waiting["ready"] == [] and waiting["waiting"][0]["opens"] == "10 AM"
    at(monkeypatch, 9)
    assert 0 < reminders.check(user)["check_again_in"] <= 1830  # knows the opening time instead of polling
    at(monkeypatch, 10)
    assert "Millet Khichdi" in reminders.check(user)["ready"][0]["text"]
    assert reminders.check(user) == {"ready": [], "waiting": [], "check_again_in": 1800}


def test_no_ping_is_promised_that_cannot_come(make_user, monkeypatch):
    monkeypatch.setattr(geo, "clock_for", lambda user: datetime(2026, 12, 25, 8, 30))
    allergic = person(city="Mumbai", allergens=["dairy"])
    assert "will not ping" in reminders.add(allergic, "paneer biryani")[0]
    guest = make_user(city="Mumbai", diet="veg")
    assert "always 8 PM" in reminders.add(guest, "khichdi")[0]
    elsewhere = person(city="Bengaluru")
    assert "waiting for ever" in reminders.add(elsewhere, "khichdi")[0]  # on no menu there
    assert not any(reminders.check(u)["waiting"] for u in (allergic, guest, elsewhere))


def test_reminders_are_private_and_can_be_stopped(monkeypatch):
    at(monkeypatch, 8)
    alice, bob = person(city="Mumbai"), person(city="Mumbai")
    reminders.add(alice, "khichdi")
    mine = reminders.check(alice)["waiting"][0]["id"]
    reminders.stop(bob, mine)
    assert reminders.check(alice)["waiting"] and not reminders.check(bob)["waiting"]
    reminders.stop(alice, mine)
    assert not reminders.check(alice)["waiting"]


@pytest.mark.parametrize("text,expected", [
    ("remind me when khichdi is available", (["khichdi"], "")), ("let me know when pizza is available", (["pizza"], "")),
    ("when khichdi is back, ping me", (["khichdi"], "")), ("khichdi jab mile tab bata dena", (["khichdi"], "")),
    ("ping me once it is available", (["idli"], "")), ("remind me when you have khichdi", (["khichdi"], "")),
    ("khichdi, ping me when available", (["khichdi"], "")), ("order a masala dosa now and ping me when khichdi is available", (["khichdi"], "order a masala dosa now and")),
    ("I don't see any khichdi here, please ping me when it is available", (["khichdi"], "")),
    ("don't forget to remind me when khichdi is available", (["khichdi"], "don't forget to")),
    ("ping me when khichdi or idli is available", (["khichdi", "idli"], "")),
    ("tell me what is available", None), ("tell me which desserts are available right now", None), ("tell me if khichdi is available", None),
    ("tell me once more what is in my cart", None), ("tell me a good dessert for after dinner", None), ("remind me what is in my cart", None),
    ("remind me when my order arrives", None), ("notify me when my order is back on track", None), ("khichdi please", None), ("is khichdi available?", None),
    ("remind me when Sweet Point opens", None), ("tell me when the restaurants open", None), ("notify me if there are any nuts in it", None)])
def test_what_counts_as_asking_for_a_reminder(text, expected):
    assert reminders.read(text, ["idli, no peanuts", "ok"]) == expected


@pytest.mark.parametrize("text,stops", [
    ("stop reminding me", True), ("don't ping me", True), ("cancel my khichdi reminder", True), ("no more pings", True),
    ("don't forget to remind me when khichdi is available", False), ("cancel my order and ping me when khichdi is available", False),
    ("I don't see any khichdi here, please ping me when it is available", False)])
def test_what_stops_the_pings(text, stops):
    assert reminders.asks_to_stop(text) == stops


def test_a_ping_survives_a_reload_and_takes_the_yes_away_from_a_waiting_receipt(monkeypatch):
    user = person(city="Mumbai")
    at(monkeypatch, 8)
    reminders.add(user, "khichdi")
    with db.Session.begin() as s:
        s.add(db.Chat(user_id=user.id, messages=[], shown="", pending={"typed_yes": True, "total": 1}))
    at(monkeypatch, 10)
    reminders.check(user)
    with db.Session() as s:
        chat = s.get(db.Chat, user.id)
        assert "is available now" in chat.messages[-1]["content"] and chat.pending["typed_yes"] is False


def test_a_dish_sold_only_by_a_place_closed_for_good_gets_no_ping(monkeypatch):
    user = accounts.create_user(accounts.Profile(diet="nonveg", city="Chennai"))
    at(monkeypatch, 20)
    said, is_set = reminders.add(user, "butter chicken")
    assert not is_set and "never come" in said


@pytest.fixture
def chat(monkeypatch):
    at(monkeypatch, 8)
    api._hits.clear()  # many sign-ups a minute from one address are refused, here too
    with TestClient(create_app()) as client:
        email = f"user{datetime.now().timestamp()}@example.com"
        client.post("/api/signup", json={"email": email, "password": "correct-horse", "profile": {"diet": "veg", "city": "Mumbai"}})
        client.say = lambda text: client.post("/api/chat", json={"text": text}).text
        client.waiting = lambda: [x["dish"] for x in client.post("/api/reminders/check").json()["waiting"]]
        yield client


def test_an_allergy_said_with_a_reminder_is_kept(chat):
    chat.say("I am allergic to peanuts, ping me when khichdi is available")
    assert chat.waiting() == ["khichdi"]
    assert chat.get("/api/cart").json()["applied_rules"]["excluded_allergens"] == ["peanut"]


def test_a_reminder_never_counts_as_a_yes(chat, monkeypatch):
    at(monkeypatch, 12)
    assert '"status": "ready"' in chat.say("idli sambar")
    monkeypatch.setattr(reminders, "look", lambda user, dish: {"state": "closed", "restaurant": "X", "minutes": 60, "opens": "6 PM"})
    said = chat.say("yes, and ping me when khichdi is available")
    assert "Nothing is ordered yet" in said and '"type": "receipt"' in said and '"type": "order"' not in said
    assert '"type": "order"' in chat.say("yes")  # the receipt was still there


def test_a_ping_quotes_the_dish_that_an_order_would_pick(monkeypatch):
    at(monkeypatch, 12)
    for taste in ("", "not too spicy", "spicy"):
        user = person(city="Mumbai", taste=taste)
        ping = reminders.look(user, "khichdi")
        found = search.search(user, query=f"{ping['name']} from {ping['restaurant']}").results[0]  # what "Order it" sends
        assert (found.name, found.dishes[0].name, found.dishes[0].price) == (ping["restaurant"], ping["name"], ping["price"])


def test_moving_to_another_city_empties_the_cart_but_keeps_allergies(chat, monkeypatch):
    at(monkeypatch, 12)
    chat.say("idli sambar, no peanuts")
    assert chat.get("/api/cart").json()["lines"]
    chat.put("/api/profile", json={"diet": "veg", "city": "Pune"})
    cart = chat.get("/api/cart").json()
    assert cart["lines"] == [] and cart["applied_rules"]["excluded_allergens"] == ["peanut"]


def test_an_order_beside_a_reminder_is_not_lost(chat, monkeypatch):
    at(monkeypatch, 12)  # khichdi is open already, so there is nothing to wait for
    said = chat.say("order an idli sambar now and ping me when khichdi is available")
    assert "available right now" in said and '"type": "receipt"' in said
    assert "Idli" in chat.get("/api/cart").json()["lines"][0]["name"] and chat.waiting() == []


def test_an_edit_beside_a_reminder_is_not_lost(chat, monkeypatch):
    at(monkeypatch, 12)
    chat.say("idli sambar")
    quantity = lambda: [x["quantity"] for x in chat.get("/api/cart").json()["lines"]]
    chat.say("make it two and ping me when pizza is available")
    assert quantity() == [2]
    chat.say("stop reminding me and make it three")
    assert quantity() == [3]
    chat.say("yes")
    chat.say("cancel my order and ping me when pizza is available")
    assert chat.get("/api/orders").json()[0]["status"] == "CANCELLED"


@pytest.mark.parametrize("said", ["stop reminding me but don't cancel my order", "don't cancel my order", "order cancel mat karo",
                                  "मेरा ऑर्डर कैंसल न करो", "ऑर्डर रद्द ना करें", "क्या मेरा ऑर्डर कैंसल हो गया?", "मेरा ऑर्डर कैंसल क्यों हुआ?",
                                  "kya mera order cancel ho gaya?", "did you cancel my order?",
                                  "ping me when pizza is available, and please don't cancel my order"])
def test_an_order_is_not_cancelled_by_asking_to_keep_it(chat, monkeypatch, said):
    at(monkeypatch, 12)
    chat.say("idli sambar"), chat.say("yes")
    chat.say(said)
    assert chat.get("/api/orders").json()[0]["status"] != "CANCELLED"


@pytest.mark.parametrize("said", ["cancel my order", "मेरा ऑर्डर कैंसल करो", "order cancel kar do", "can you cancel my order", "please cancel the order"])
def test_an_order_is_cancelled_by_asking(chat, monkeypatch, said):
    at(monkeypatch, 12)
    chat.say("idli sambar"), chat.say("yes")
    chat.say(said)
    assert chat.get("/api/orders").json()[0]["status"] == "CANCELLED"


def test_one_verb_can_cancel_both(chat, monkeypatch):
    at(monkeypatch, 12)
    chat.say("idli sambar"), chat.say("yes")
    chat.say("cancel my reminders and my order")
    assert chat.get("/api/orders").json()[0]["status"] == "CANCELLED"


@pytest.mark.parametrize("said", ["ping me when pizza is available so I can order two plates", "stop reminding me but don't remove the idli",
                                  "ping me when pizza is available, I want two plates of it"])
def test_words_about_the_reminder_leave_the_cart_alone(chat, monkeypatch, said):
    at(monkeypatch, 12)
    chat.say("idli sambar")
    chat.say(said)
    assert [x["quantity"] for x in chat.get("/api/cart").json()["lines"]] == [1]


def test_genie_says_which_reminders_are_left(chat):
    chat.say("remind me when khichdi is available")
    assert "no more pings" in chat.say("stop reminding me, I already ate a dosa") and chat.waiting() == []
    chat.say("remind me when khichdi is available"), chat.say("remind me when idli is available")
    assert "still watching for idli" in chat.say("cancel my khichdi reminder")


def test_nobody_is_told_to_say_yes_to_a_blocked_receipt(chat, monkeypatch):
    at(monkeypatch, 12)
    chat.say("paneer biryani")
    said = chat.say("I am allergic to dairy, ping me when pizza is available")
    assert '"status": "blocked"' in said and "Say yes" not in said and "unsafe" in said
    assert '"type": "order"' not in chat.say("yes")


def test_a_closed_restaurant_is_called_closed(chat, monkeypatch):
    at(monkeypatch, 23)  # the late-night kitchens are still open, this one is not
    said = chat.say("Urban Kitchen 14 khichdi")
    assert "Urban Kitchen 14 is closed right now and opens at 10 AM" in said and "no match" not in said


def test_cancelling_one_reminder_leaves_the_other(chat):
    chat.say("remind me when khichdi is available")
    chat.say("remind me when idli is available")
    chat.say("cancel my khichdi reminder")
    assert chat.waiting() == ["idli"]


def test_reminders_in_the_chat(monkeypatch):
    at(monkeypatch, 8)
    with TestClient(create_app()) as client:
        profile = {"diet": "veg", "city": "Mumbai"}
        client.post("/api/signup", json={"email": "khichdi-fan@example.com", "password": "correct-horse", "profile": profile})
        say = lambda text: client.post("/api/chat", json={"text": text}).text
        assert "offer_reminder" in say("khichdi")
        assert "opens at 10 AM" in say("remind me when it is available")
        assert client.post("/api/reminders/check").json()["waiting"][0]["dish"] == "khichdi"
        say("stop reminding me")
        assert client.post("/api/reminders/check").json()["waiting"] == []


def test_a_database_from_before_these_features_is_upgraded(tmp_path, monkeypatch):
    if db.engine.dialect.name == "postgresql":  # like the live one
        with db.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("DROP DATABASE IF EXISTS old_twiggy"))
            conn.execute(text("CREATE DATABASE old_twiggy"))
        old = create_engine(db.engine.url.set(database="old_twiggy"))
    else:
        old = create_engine(f"sqlite:///{tmp_path}/old.db")
    db.Base.metadata.create_all(old)
    with old.begin() as conn:
        row = {"diet": "veg", "allergens": [], "budget": 500, "city": "Pune", "address": "", "lat": 18.5, "lng": 73.8, "is_eval": False}
        for name, saved in (("a", ["but too spicy"]), ("b", ["extra masala", "sesame"]), ("c", ["love fish but it gives me rash"]), ("d", ["too much masala"])):
            conn.execute(db.User.__table__.insert(), {**row, "name": name, "untracked_allergens": saved})
        conn.execute(text("ALTER TABLE users DROP COLUMN taste"))
        conn.execute(text("DROP TABLE reminders"))
    monkeypatch.setattr(db, "engine", old)
    db.init_db(), db.init_db()  # the second start changes nothing
    assert "taste" in {c["name"] for c in inspect(old).get_columns("users")} and inspect(old).has_table("reminders")
    with old.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM restaurants")) == 120
        users = {n: (saved, taste) for n, saved, taste in conn.execute(select(db.User.name, db.User.untracked_allergens, db.User.taste))}
    assert users == {"a": ([], "not too spicy"), "b": (["extra masala", "sesame"], ""), "c": (["love fish but it gives me rash"], ""), "d": (["too much masala"], "")}
    old.dispose()


def test_when_everything_is_closed_people_are_told_when_it_opens(monkeypatch):
    at(monkeypatch, 3)
    for query in ("something nice", "khichdi"):
        notes = search.search(person(city="Mumbai"), query=query).notes
        assert any("closed at this hour" in n and "10 AM" in n for n in notes)
