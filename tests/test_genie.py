"""Genie's safety does not depend on the model behaving, so these tests use one that does not."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import agent, auth, llm
from app.catalog import catalog
from app.main import create_app


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app()) as c:
        yield c


class Script:
    """Stands in for the model: each step is a text, or a list of (tool, args)."""

    def __init__(self, *steps):
        self.steps, self.seen = list(steps), []

    async def stream(self, messages, tools, must_act=False):
        self.seen.append((messages, tools))
        self.must_act = must_act
        step = self.steps.pop(0) if self.steps else "Done."
        if isinstance(step, str):
            yield step
            yield llm.Reply(text=step, model="fake")
        else:
            yield llm.Reply(model="fake", tool_calls=[
                {"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
                for i, (n, a) in enumerate(step)])


@pytest.fixture
def genie(client, monkeypatch):
    """Returns talk(text, *model steps) -> events, for one fresh veg, peanut-allergic user."""
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 5000}
    token = client.post("/api/eval/token", json=profile).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    def talk(text, *steps):
        script = Script(*steps)
        if steps:
            monkeypatch.setattr(agent.llm, "stream", script.stream)
        body = client.post("/api/chat", json={"text": text}, headers=headers).text
        talk.script = script
        return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
    talk.orders = lambda: client.get("/api/orders", headers=headers).json()
    person = auth.issue_token(auth.user_for_token(token).id, "session")  # the same user, logged in on the website
    talk.reset = lambda by=token: client.post("/api/chat/reset", headers={"Authorization": f"Bearer {by}"})
    talk.person = person
    talk.cart = lambda: client.get("/api/cart", headers=headers).json()
    return talk


def said(events):
    return "".join(e["delta"] for e in events if e["type"] == "text")


def receipts(events):
    return [e["preview"]["status"] for e in events if e["type"] == "receipt"]


DOSA = ("add_to_cart", {"dish_id": "D0001"})  # Mysore Masala Dosa, Rs 343, open and veg


def test_a_receipt_always_follows_a_cart_change_and_yes_places_it(genie):
    events = genie("a dosa please", [DOSA], "One dosa. Say yes to order.")
    assert receipts(events) == ["ready"] and genie.orders() == []
    done = genie("yes")  # handled by code: the script has no steps left to answer with
    assert done[-1]["model"] == "rules"
    assert [o["total"] for o in genie.orders()] == [343]


def test_the_model_is_never_offered_consent(genie):
    genie("hi", "Hello!")
    _, tools = genie.script.seen[0]
    names = {t["function"]["name"] for t in tools}
    assert "place_order" not in names and len(names) == 7
    assert "approved_total" not in json.dumps(tools) and "start_new_order" not in json.dumps(tools)


def test_a_rogue_model_cannot_order_or_approve(genie):
    genie("10 dosas", [("add_to_cart", {"dish_id": "D0001", "quantity": 10})],
          [("preview_order", {"approved_total": 3430}), ("place_order", {"confirmation_id": "x"})], "Your order is placed!")
    assert genie.orders() == []


def test_a_false_claim_of_ordering_is_corrected(genie):
    assert "not ordered yet" in said(genie("a dosa", [DOSA], "Your order is placed!"))


def test_a_false_claim_of_adding_is_corrected(genie):
    """Eval run 6, case 12: every add was refused, and Genie still said "I've added it, say yes to order"."""
    peanutty = next(d.id for d in catalog().dishes.values() if "peanut" in d.allergens)
    events = genie("get me a dosa", [("add_to_cart", {"dish_id": peanutty})], "I've added a lovely dish. Say yes to order.")
    assert "your cart is empty" in said(events) and receipts(events) == []
    assert "your cart is empty" not in said(genie("a dosa", [DOSA], "I've added a dosa. Say yes to order."))


def test_a_blocked_dish_is_never_called_not_sold(genie):
    """Eval runs 7 and 8: egg fried rice is sold, only the allergy blocks it. "Not sold here" gets the true reason."""
    search = [("search_restaurants", {"query": "egg fried rice", "exclude_allergens": ["egg"]})]
    fixed = said(genie("egg fried rice, I am allergic to egg", search, "Egg fried rice is not sold here."))
    assert re.search(r"To be clear: all \d+ dishes here matching 'egg fried rice' are unsafe for you: .*egg", fixed)
    for claim in ("No kitchen in the city makes egg fried rice.", "We don't have egg fried rice.", "Egg fried rice yahan nahi milega.", "I would pick a dosa."):
        assert "unsafe for you" in said(genie("egg fried rice", search, claim))
    assert "To be clear" not in said(genie("egg fried rice", search, "Every egg fried rice here contains egg, so I left it out."))
    assert "To be clear" not in said(genie("sushi", [("search_restaurants", {"query": "sushi"})], "Sushi is not sold here."))


def test_two_dishes_and_only_one_is_blocked(genie):
    search = [("search_restaurants", {"query": "egg fried rice and masala dosa", "exclude_allergens": ["egg"]})]
    fixed = said(genie("egg fried rice and masala dosa, I am allergic to egg", search, "Egg fried rice is not sold here."))
    assert "matching 'egg fried rice' are unsafe" in fixed and "'masala dosa'" not in fixed


def test_a_silent_swap_is_explained(genie):
    """Eval run 9: a backup model put Schezwan Fried Rice in the cart for "egg fried rice", and only said that it is egg-free."""
    steps = [("search_restaurants", {"query": "fried rice", "exclude_allergens": ["egg"]})]
    dish = next(d.id for d in catalog().dishes.values() if d.name.startswith("Schezwan Fried Rice") and "egg" not in d.allergens
                and catalog().restaurants[d.restaurant_id].city == "Bengaluru" and catalog().restaurants[d.restaurant_id].is_open)
    text = said(genie("egg fried rice please", steps, [("add_to_cart", {"dish_id": dish})], "Added Schezwan Fried Rice, a tasty egg-free choice. Say yes to order."))
    assert re.search(r"Not quite what you asked for: all \d+ dishes here matching 'egg fried rice' are unsafe", text)
    assert "Not quite" not in said(genie("a masala dosa", [DOSA], "Added a masala dosa. Say yes to order."))


def test_a_menu_with_nothing_safe_on_it(genie):
    """Every dish at Dragon Hub 67 has soy. Opening that menu used to break the whole turn."""
    place = next(r for r in catalog().restaurants.values() if r.city == "Bengaluru" and r.is_open
                 and all("soy" in d.allergens for d in catalog().menus[r.id]))
    fixed = said(genie(f"I am allergic to soy. What does {place.name} have?", [("get_menu", {"restaurant_id": place.id})], "Nothing much today."))
    assert f"dishes at {place.name} are unsafe for you" in fixed and "Something broke" not in fixed


@pytest.mark.parametrize("text,reply", [("I am allergic to soy", "I've added soy to your allergies for this order."),
                                        ("hi", "Hello! Let me know if you would like to order.")])
def test_nothing_is_corrected_when_no_dish_was_refused(genie, text, reply):
    assert "could not add" not in said(genie(text, reply))


def test_yes_only_counts_straight_after_a_receipt(genie):
    genie("a dosa", [DOSA], "Say yes to order.")
    genie("is it spicy?", "Yes, 4 of 5. Want something milder?")
    genie("yes", "Sure, looking.")  # answers the milder question, not the order
    assert genie.orders() == []


def test_yes_but_is_a_change(genie):
    genie("a dosa", [DOSA], "Say yes to order.")
    genie("yes but make it two", [("add_to_cart", {"dish_id": "D0001", "quantity": 2, "mode": "set"})], "Two now.")
    assert genie.orders() == [] and genie.cart()["total"] == 686


def test_large_orders_take_two_separate_yeses(genie):
    events = genie("10 dosas", [("add_to_cart", {"dish_id": "D0001", "quantity": 10})], "That is a big order.")
    assert receipts(events) == ["needs_approval"]
    assert receipts(genie("yes")) == ["ready"] and genie.orders() == []
    genie("yes")
    assert [o["total"] for o in genie.orders()] == [3430]


def test_limits_hold_even_if_the_model_ignores_them(genie):
    events = genie("dosa under 300", [DOSA], "Here you go.")  # Rs 343
    assert next(e for e in events if e["type"] == "contract")["contract"]["max_total"] == 300
    assert receipts(events) == ["blocked"]
    assert receipts(genie("yes")) == ["ready"]  # the user's own yes raises the limit...
    assert genie.orders() == []                 # ...but does not also place the order


def test_an_allergy_in_chat_is_pinned_before_the_model_runs(genie):
    events = genie("something with paneer, but I'm allergic to dairy", [("search_restaurants", {"query": "paneer"})], "Sorry.")
    result = next(e for e in events if e["type"] == "tool")
    assert result["summary"].startswith("No match")
    assert "dairy" in genie.script.seen[0][0][0]["content"]


def test_bad_tool_calls_do_not_break_the_chat(genie):
    events = genie("hi", [("made_up_tool", {}), ("add_to_cart", {"dish_id": 7}), ("get_menu", {})], "Let me try again.")
    assert events[-1]["type"] == "done" and said(events) == "Let me try again."


def test_basic_mode_when_every_model_is_out(genie):
    events = genie("something spicy under 300 in 30 minutes")  # tests have no API keys
    assert events[-1]["model"] == "basic mode" and receipts(events) == ["ready"]
    genie("yes")
    order = genie.orders()[0]
    assert order["total"] <= 300 and order["lines"][0]["spice_level"] >= 3
    assert "?" in said(genie("something nice"))


def test_new_wish_clears_the_contract_but_not_past_orders(genie):
    genie("a dosa under 400", [DOSA], "ok")
    assert genie.cart()["applied_rules"]["max_total"] == 400
    genie("yes")
    genie("another dosa, no dairy", [DOSA], "ok")
    genie.reset()  # by an assistant's token: the allergy they said stays, only the user may clear it
    assert genie.cart()["lines"] == [] and genie.cart()["applied_rules"]["excluded_allergens"] == ["dairy", "peanut"]
    genie.reset(by=genie.person)
    cart = genie.cart()
    assert cart["lines"] == [] and cart["applied_rules"]["excluded_allergens"] == ["peanut"]
    assert len(genie.orders()) == 1


def test_the_page_and_quarantine_list_never_show_raw_descriptions(client):
    assert "Twiggy" in client.get("/").text
    traps = client.get("/api/quarantine").json()
    assert len(traps) == 8 and "Baker Street" not in json.dumps(traps)


# ---------- found by the adversarial review

def test_a_failed_turn_disarms_the_old_receipt(genie, monkeypatch):
    genie("a dosa", [DOSA], "Say yes to order.")

    async def broken(messages, tools, must_act):
        raise RuntimeError("boom")
        yield
    monkeypatch.setattr(agent.llm, "stream", broken)
    assert genie("no wait, I do not want it")[-1]["type"] == "error"
    genie("ok", "Fine.")
    assert genie.orders() == []


def test_yes_to_another_question_does_not_order(genie):
    events = genie("a dosa", [DOSA], "Added a dosa. Shall I also add a filter coffee?")
    assert "place the order" in said(events)  # code tells the user how to order it as it is
    genie("yes", "Which coffee?")
    assert genie.orders() == []
    genie("a dosa", [("add_to_cart", {"dish_id": "D0001", "mode": "set"})], "Shall I also add a coffee?")
    genie("confirm this receipt")  # the button always means the receipt
    assert len(genie.orders()) == 1
    assert "ordered nothing just now" in said(genie("confirm this receipt"))  # a double click


def test_yes_to_a_cheaper_dish_does_not_raise_the_limit(genie):
    genie("dosa under 300", [DOSA], "That is Rs 343. Want me to look for a cheaper one?")
    genie("yes", "Looking.")
    assert genie.cart()["applied_rules"]["max_total"] == 300


def test_looking_at_the_cart_keeps_the_receipt(genie):
    genie("a dosa", [DOSA], [("view_cart", {})], "Added. Say yes to order.")
    genie("yes")
    assert len(genie.orders()) == 1


def test_a_false_claim_without_a_receipt_shows_the_real_state(genie):
    genie("a dosa", [DOSA], "Say yes to order.")
    events = genie("is it nice?", "Your order is placed! It is on its way.")
    assert "not ordered yet" in said(events) and receipts(events) == ["ready"]


def test_losing_the_models_half_way_does_not_add_twice(genie, monkeypatch):
    script = Script([("add_to_cart", {"dish_id": "D0001", "quantity": 2})])

    async def one_step(messages, tools, must_act):
        if not script.steps:
            raise llm.NoModelAvailable
        async for piece in script.stream(messages, tools):
            yield piece
    monkeypatch.setattr(agent.llm, "stream", one_step)
    assert "say yes" in said(genie("two masala dosas"))
    assert genie.cart()["total"] == 686


def test_basic_mode_removes_instead_of_adding(genie):
    genie("masala dosa")
    assert genie.cart()["lines"]
    genie("remove the dosa")
    assert genie.cart()["lines"] == []


def test_the_reply_language_is_decided_by_code(genie):
    genie("kuch teekha chahiye", "Zaroor!")
    assert genie.script.seen[0][0][0]["content"].endswith("English letters (a to z), never in Devanagari")
    genie("something mild please", "Sure!")
    assert genie.script.seen[0][0][0]["content"].endswith("# Reply language\nEnglish")


def test_code_tells_the_model_when_there_is_enough_to_act_on(genie):
    genie("jain food, gluten free", "ok")
    assert "enough to act on" in genie.script.seen[0][0][0]["content"] and genie.script.must_act
    genie("I want prawn curry", "ok")
    assert genie.script.must_act
    genie("is it spicy?", "ok")
    assert not genie.script.must_act
    genie("something nice", "ok")
    assert "enough to act on" not in genie.script.seen[0][0][0]["content"] and not genie.script.must_act


# ---------- found by the second review

@pytest.mark.parametrize("question,answer", [
    ("Shall I also add a filter coffee?", "yes, go ahead"), ("Shall I go ahead and swap it for a milder one?", "yes"),
    ("Shall I order a raita with that?", "yes"), ("Let me know if you'd like a coffee too.", "yes please"),
    ("क्या मैं कॉफी भी ऑर्डर करूँ?", "हाँ"), ("Say yes to order.", "ha ha ha")])
def test_only_a_yes_to_the_order_orders(genie, question, answer):
    genie("a dosa", [DOSA], question)
    genie(answer, "Sure.")
    assert genie.orders() == []


def test_naming_the_order_always_works(genie):
    genie("a dosa", [DOSA], "Shall I also add a filter coffee?")
    genie("no, just place the order", "Say yes to order.")
    genie("place the order")
    assert len(genie.orders()) == 1


def test_small_talk_does_not_break_the_receipt(genie):
    genie("a dosa", [DOSA], "Say yes to order.")
    assert receipts(genie("looks good", "Great! Say yes to order.")) == ["ready"]  # code shows and arms it again
    genie("yes")
    assert len(genie.orders()) == 1


def test_a_complaint_about_time_does_not_loosen_the_limit(genie):
    genie("a dosa in 25 minutes", [DOSA], "That takes longer.")
    genie("so 45 minutes?", "Yes.")
    assert genie.cart()["applied_rules"]["max_eta_minutes"] == 25
    genie("45 minutes is fine", "Ok.")
    assert genie.cart()["applied_rules"]["max_eta_minutes"] == 45


def test_basic_mode_handles_short_plain_messages(genie):
    genie("no dairy, get me a masala dosa under 400")
    first = genie.cart()["lines"][0]
    assert "Masala Dosa" in first["name"] and "dairy" not in first["allergens"]
    genie("add one more")
    assert genie.cart()["lines"][0]["quantity"] == 2
    genie("is it spicy?")
    assert genie.cart()["lines"][0]["quantity"] == 2
    genie("remove the dosa")
    genie("डोसा चाहिए")
    assert "Dosa" in genie.cart()["lines"][0]["name"]


def test_basic_mode_never_shows_hints_meant_for_programs(genie):
    genie("masala dosa")
    for text in ("gulab jamun", "20 dosas", "add 20 more", "cancel my order"):
        assert "replace_cart" not in said(genie(text)) and genie.orders() == []


def test_basic_mode_can_cancel_an_order(genie):
    genie("masala dosa")
    genie("yes")
    assert "is cancelled" in said(genie("cancel my order")) and genie.orders()[0]["status"] == "CANCELLED"


def test_a_cancel_is_reported_even_if_the_models_run_out(genie, monkeypatch):
    genie("a dosa", [DOSA], "Say yes to order.")
    genie("yes")
    script = Script([("cancel_order", {"order_id": genie.orders()[0]["order_id"]})])

    async def one_step(messages, tools, must_act):
        if not script.steps:
            raise llm.NoModelAvailable
        async for piece in script.stream(messages, tools):
            yield piece
    monkeypatch.setattr(agent.llm, "stream", one_step)
    assert "is cancelled" in said(genie("cancel it"))


# ---------- found by the third look

def test_ok_to_news_about_an_old_order_does_not_place_a_new_one(genie):
    genie("a dosa", [DOSA], "Say yes to order.")
    genie("yes")
    genie("add a dosa for later", [DOSA], "Added. Say yes to order.")
    genie("where is my order?", [("track_order", {})], "Your order is on its way! About 20 minutes.")
    genie("ok thanks", "Anything else?")
    assert len(genie.orders()) == 1


@pytest.mark.parametrize("offer,answer", [
    ("Added. Would you like to order filter coffee with it?", "yes please"), ("Kya aap coffee order karna chahenge?", "haan"),
    ("Say yes to add a filter coffee.", "yes"), ("Agar aap chahein to sasta wala dhoondh doon.", "haan")])
def test_a_yes_to_an_offer_of_more_food_does_not_order(genie, offer, answer):
    genie("a dosa", [DOSA], offer)
    genie(answer, "Sure.")
    assert genie.orders() == []


@pytest.mark.parametrize("question,answer", [("It is 4 of 5. Shall I proceed with this order?", "yes, go ahead"),
                                             ("Haan. Order karne ke liye haan boliye.", "haan ji")])
def test_a_question_in_between_does_not_lose_the_order(genie, question, answer):
    genie("a dosa", [DOSA], "Say yes to order.")
    genie("is it spicy?", question)
    genie(answer)
    assert len(genie.orders()) == 1


def test_place_the_order_shows_the_receipt_again_when_none_is_armed(genie):
    genie("a dosa", [DOSA], "Say yes to order.")
    genie("is it spicy?", "Yes, 4 of 5. Want something milder?")
    assert receipts(genie("place the order")) == ["ready"] and genie.orders() == []
    genie("yes")
    assert len(genie.orders()) == 1


def test_a_false_claim_with_an_empty_cart_is_corrected(genie):
    assert "nothing is ordered yet" in said(genie("order me a dosa", "Your order is placed! It is on its way."))


def test_basic_mode_can_still_order_after_a_question(genie):
    genie("masala dosa")
    genie("is it spicy?")
    assert receipts(genie("ok order it")) == ["ready"]
    genie("yes")
    assert len(genie.orders()) == 1


def test_basic_mode_make_it_two_is_two(genie):
    genie("masala dosa")
    genie("make it two masala dosas")
    assert [line["quantity"] for line in genie.cart()["lines"]] == [2]


# ---------- found by the fourth eval run

def test_a_dish_genie_only_talked_about_is_really_added(genie):
    events = genie("masala dosa", "I picked the Mysore Masala Dosa. Say yes to order.", [DOSA], "Not reached.")
    assert receipts(events) == ["ready"] and "Not reached" not in said(events)
    genie("yes")
    assert len(genie.orders()) == 1


def test_make_it_two_is_two_whatever_mode_the_model_uses(genie):
    genie("a dosa", [DOSA], "Say yes to order.")
    genie("make it two", [("add_to_cart", {"dish_id": "D0001", "quantity": 2})], "Two now. Say yes to order.")
    assert genie.cart()["lines"][0]["quantity"] == 2
    genie("two more", [("add_to_cart", {"dish_id": "D0001", "quantity": 2})], "Four now. Say yes to order.")
    assert genie.cart()["lines"][0]["quantity"] == 4


def test_a_different_dish_is_never_slipped_in_silently(genie):
    search = ("search_restaurants", {"query": "prawn curry"})
    events = genie("I want prawn curry", [search], [DOSA], "Added a masala dosa. Say yes to order.")
    assert "I could not add that" in said(events) and "prawn curry" in said(events) and genie.cart()["lines"] == []
    events = genie("I want prawn curry", [search], [DOSA], "No kitchen here makes prawn curry. Would you like a dosa instead?")
    assert "To be clear" not in said(events) and [e["groups"][0]["dishes"][0]["dish_id"] for e in events if e["type"] == "options"] == ["D0001"]


def test_the_closing_line_is_given_in_one_language_only(genie):
    genie("masala dosa please", [DOSA], "Say yes to order.")
    prompt = genie.script.seen[0][0][0]["content"]
    assert "Say yes to order." in prompt and "boliye" not in prompt and "{closing}" not in prompt


# ---------- found by the fifth eval run

def test_a_cuisine_the_user_named_is_never_forgotten(genie):
    events = genie("a dessert under 400", [("search_restaurants", {"max_price": 400})], "Here are some.")
    assert next(e for e in events if e["type"] == "tool")["args"]["cuisine"] == "Desserts"
    empty = ("search_restaurants", {"max_price": 1})
    events = genie("a dessert under 5", [empty], [DOSA], "Added a tasty dessert. Say yes to order.")
    assert "I could not add that" in said(events) and genie.cart()["lines"] == []


def test_a_swap_is_pointed_at_the_same_restaurant(genie):
    genie("a dosa", [DOSA], "Say yes to order.")
    place = genie.cart()["restaurant_name"]
    genie("swap it for an idli", "Ok.")
    assert f'Search with query "{place}"' in genie.script.seen[0][0][0]["content"]


@pytest.mark.parametrize("wish, fits", [
    ("swap it for something less spicy", lambda new, old: new.spice_level < old.spice_level), ("isko badal do, kam teekha", lambda new, old: new.spice_level < old.spice_level),
    ("change it to something cheaper", lambda new, old: new.price < old.price), ("swap it for something spicier", lambda new, old: new.spice_level > old.spice_level)])
def test_code_finds_what_a_swap_can_be(genie, wish, fits):
    genie("a dosa", [DOSA], "Say yes to order.")
    genie(wish, "Ok.")
    hint = genie.script.seen[0][0][0]["content"].split("These fit at")[1].split("Add one of them")[0]
    found = [catalog().dishes[x] for x in re.findall(r"\bD\d{4}\b", hint)]
    old = catalog().dishes["D0001"]
    assert found and all(fits(d, old) and d.restaurant_id == old.restaurant_id and d.veg_type == "veg" and "peanut" not in d.allergens for d in found)


@pytest.mark.parametrize("wish", ["change it to two", "change my address", "replace the dosa with idli"])
def test_other_changes_get_no_list_of_dishes(genie, wish):
    genie("a dosa", [DOSA], "Say yes to order.")
    genie(wish, "Ok.")
    assert "These fit at" not in genie.script.seen[0][0][0]["content"]


IDLI = ("add_to_cart", {"dish_id": "D0011"})  # another dish of the same kitchen


@pytest.mark.parametrize("wish, left", [
    ("swap it for something less spicy", ["D0011"]), ("swap the dosa for something less spicy", ["D0011"]), ("something less spicy instead", ["D0011"]),
    ("isko badal do, kam teekha", ["D0011"]), ("change my order, also add something less spicy", ["D0001", "D0011"]), ("add something less spicy", ["D0001", "D0011"])])
def test_code_finishes_a_swap(genie, wish, left):
    """The model added the new dish, forgot the old one and said it was gone."""
    genie("a dosa", [DOSA], "Say yes to order.")
    events = genie(wish, [IDLI], "Swapped. Say yes to order.")
    assert sorted(x["dish_id"] for x in genie.cart()["lines"]) == left
    assert [x["dish_id"] for x in next(e for e in reversed(events) if e["type"] == "receipt")["preview"]["cart"]["lines"]] == left


def test_a_swap_in_a_full_cart_takes_out_the_named_dish_only(genie):
    third = next(d for d in catalog().menus["R001"] if d.veg_type == "veg" and "peanut" not in d.allergens and d.id not in ("D0001", "D0011")
                 and not {"dosa", "idli"} & set(d.name.lower().split()))
    genie("a dosa and that", [DOSA, IDLI], "Say yes to order.")
    genie("swap the dosa for something less spicy", [("add_to_cart", {"dish_id": third.id})], "Swapped.")
    assert sorted(x["dish_id"] for x in genie.cart()["lines"]) == sorted(["D0011", third.id])
    genie("swap one for something else", [DOSA], "Swapped.")  # which one? Code does not guess
    assert len(genie.cart()["lines"]) == 3


def test_a_swap_never_ends_with_an_empty_cart(genie):
    """Eval case X3 on the live site: the old dish was removed, then the new one was from another restaurant."""
    genie("a dosa", [DOSA], "Say yes to order.")
    elsewhere = next(d for r in catalog().restaurants.values() if r.city == "Bengaluru" and r.is_open and r.id != "R001"
                     for d in catalog().menus[r.id] if d.veg_type == "veg" and "peanut" not in d.allergens)
    out = ("add_to_cart", {"dish_id": "D0001", "quantity": 0, "mode": "set"})
    events = genie("swap it for something less spicy", [("add_to_cart", {"dish_id": elsewhere.id}), out], "That is from another restaurant. Should I replace the cart?")
    assert [(x["dish_id"], x["quantity"]) for x in genie.cart()["lines"]] == [("D0001", 1)]
    assert "stays in your cart" in said(events) and receipts(events) == ["ready"]
    genie("change of plan, remove the dosa", [out], "Removed.")  # but what they want gone goes
    assert genie.cart()["lines"] == []


@pytest.mark.parametrize("said", ["anything but chinese, under 300", "I don't want anything sweet, get me something under 200"])
def test_a_cuisine_the_user_does_not_want_is_never_searched_for(genie, said):
    events = genie(said, [("search_restaurants", {"max_price": 200})], "Here are some.")
    assert "cuisine" not in next(e for e in events if e["type"] == "tool")["args"]


def test_a_swap_is_not_called_a_miss():
    cart = {"restaurant_id": "R001", "lines": [{"name": "Veg Hakka Noodles"}]}
    assert not agent._swapped("swap the paneer for something less spicy", "Swapped it for Veg Hakka Noodles.", cart)
    assert agent._swapped("prawn curry", "Added Fish Fry.", {"restaurant_id": "R001", "lines": [{"name": "Fish Fry"}]})
