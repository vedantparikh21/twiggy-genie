"""An order for a friend: the user's own diet becomes a note on this one receipt. Only a tap by the user can do that."""
import json

import pytest

from app import agent, api, contract, wish
from app.catalog import catalog
from tests.test_genie import Script, client, receipts, said  # noqa: F401  (fixture)

LEFT_OUT = [("search_restaurants", {"query": "chicken biryani"})]


@pytest.fixture
def visitor(client, monkeypatch):  # noqa: F811
    """talk(text, *model steps) for someone who is on the website as a guest."""
    def start(diet="jain", allergens=("peanut",), city="Mumbai", token=None):
        client.cookies.clear()
        api._hits.clear()  # many guests a minute from one address are refused, here too
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if not token:
            assert client.post("/api/guest", json={"diet": diet, "allergens": list(allergens), "city": city, "budget": 5000}).status_code == 201

        def talk(text, *steps):
            monkeypatch.setattr(agent.llm, "stream", Script(*steps).stream)
            body = client.post("/api/chat", json={"text": text}, headers=headers).text
            return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        talk.cart = lambda: client.get("/api/cart", headers=headers).json()
        talk.orders = lambda: client.get("/api/orders", headers=headers).json()
        return talk
    yield start
    client.cookies.clear()


def offers(events):
    return [e for e in events if e["type"] == "offer"]


def cards(events):
    return [d for e in events if e["type"] == "options" for g in e["groups"] for d in g["dishes"]]


def test_a_dish_outside_the_diet_can_be_a_treat_for_a_friend(visitor):
    talk = visitor()
    first = talk("chicken biryani please", LEFT_OUT, "Every chicken biryani here is non-veg, so I left it out.")
    assert offers(first)[0]["send"] == agent.FRIEND and "for a friend" in said(first) and talk.cart()["lines"] == []
    assert talk.cart()["applied_rules"]["diet"] == "jain"  # asking changed nothing yet

    shown = cards(talk(agent.FRIEND))
    assert shown and all("Chicken Biryani" in d["name"] and "peanut" not in d["allergens"] for d in shown)
    assert talk.cart()["applied_rules"]["for_friend"] is True

    events = talk(f"pick {shown[0]['dish_id']} x 1")
    note = next(c for e in events if e["type"] == "receipt" for c in e["preview"]["checks"] if c["rule"] == "diet")
    assert receipts(events) == ["ready"] and note["severity"] == "warning" and "for your friend, not for you" in note["detail"] and "not jain" in note["detail"]
    talk("yes")
    assert len(talk.orders()) == 1
    after = talk.cart()["applied_rules"]
    assert after["for_friend"] is False and after["diet"] == "jain" and "peanut" in after["excluded_allergens"]  # one order only


def test_the_words_work_too_but_a_bare_yes_does_not(visitor):
    talk = visitor()
    talk("chicken biryani please", LEFT_OUT, "I left it out.")
    talk("yes", "Yes to what?")
    assert talk.cart()["applied_rules"]["for_friend"] is False
    talk("chicken biryani please", LEFT_OUT, "I left it out.")
    assert cards(talk("yes, it's for my brother")) and talk.cart()["applied_rules"]["for_friend"] is True


def test_an_allergy_stays_an_allergy_for_a_friend(visitor):
    talk = visitor(allergens=("shellfish",))
    talk("chicken biryani please", LEFT_OUT, "I left it out.")
    talk(agent.FRIEND)
    unsafe = next(d for d in catalog().dishes.values() if d.veg_type == "nonveg" and "shellfish" in d.allergens
                  and catalog().restaurants[d.restaurant_id].city == "Mumbai" and catalog().restaurants[d.restaurant_id].is_open)
    talk(f"pick {unsafe.id} x 1")
    assert talk.cart()["lines"] == []


def test_an_assistants_token_cannot_say_it_is_for_a_friend(visitor, client):  # noqa: F811
    token = client.post("/api/eval/token", json={"diet": "jain", "allergens": [], "city": "Mumbai", "budget": 5000}).json()["token"]
    talk = visitor(token=token)
    assert offers(talk("chicken biryani please", LEFT_OUT, "I left it out.")) == []
    talk(agent.FRIEND)
    talk("it is for my friend", "All right.")
    assert talk.cart()["applied_rules"]["for_friend"] is False and talk.cart()["applied_rules"]["diet"] == "jain"


def test_the_user_can_take_it_back(visitor, client):  # noqa: F811
    talk = visitor()
    talk("chicken biryani please", LEFT_OUT, "I left it out.")
    dish = cards(talk(agent.FRIEND))[0]["dish_id"]
    talk(f"pick {dish} x 1")
    assert client.delete("/api/contract/for_friend").json()["applied_rules"]["diet"] == "jain"
    assert receipts(talk("review my order")) == ["blocked"]
    talk("yes")
    assert talk.orders() == []


@pytest.mark.parametrize("text", ["something south indian", "a pizza please", "no egg please, something sweet", "what can I eat"])
def test_nothing_is_offered_when_the_diet_is_not_in_the_way(visitor, text):
    assert offers(visitor()(text, "Here you go.")) == []


def test_what_counts_as_for_a_friend():
    for yes in ("yes, it's for my brother", "dost ke liye hai", "it is for a friend", "हाँ, दोस्त के लिए है", "for my wife"):
        assert wish.is_for_a_friend(yes), yes
    for more in ("yes for my friend thanks", "yes, for my little brother", "papa ke liye hai", "haan dost ke liye hi hai", "for my kids"):
        assert wish.is_for_a_friend(more), more
    for no in ("get me a masala dosa for my wife", "then a veg biryani for my friend", "nah, never for my friend", "cancel that, for my friend something sweet",
               "yes for my friend, she is allergic to dairy", "yes", "it's not for a friend", "is it for a friend?", "haan bhai", "no, for me", "my friend is allergic to nuts"):
        assert not wish.is_for_a_friend(no), no


def offered(visitor, wish_, **who):
    talk = visitor(**who)
    talk(wish_, [("search_restaurants", {"query": wish_})], "I left it out.")
    return talk


def test_an_allergy_said_with_the_answer_counts(visitor):
    talk = offered(visitor, "butter chicken", diet="veg", city="Delhi", allergens=())
    events = talk("yes for my friend, she is allergic to dairy")
    assert talk.cart()["applied_rules"]["excluded_allergens"] == ["dairy"] and offers(events) == cards(events) == []  # each one has butter
    talk = offered(visitor, "chicken biryani", diet="veg", allergens=())
    events = talk("yes for my friend, but not above 250 rupees")
    rules = talk.cart()["applied_rules"]
    assert rules["max_total"] == 250 and not rules["for_friend"] and offers(events) and "counts for your friend too" in said(events)
    shown = cards(talk(agent.FRIEND))
    assert shown and all(d["price"] <= 250 for d in shown)


@pytest.mark.parametrize("text", ["get me a masala dosa for my wife", "nah, never for my friend", "cancel that, for my friend something sweet"])
def test_a_new_wish_for_someone_does_not_open_the_diet(visitor, text):
    talk = offered(visitor, "chicken biryani", diet="veg", allergens=())
    talk(text, "All right.")
    assert talk.cart()["applied_rules"] | {"max_total": None} == visitor(diet="veg", allergens=()).cart()["applied_rules"]


def test_the_friends_own_diet_holds(visitor):
    talk = visitor(diet="veg", allergens=())
    talk("my friend is jain", "Noted.")
    assert offers(talk("paneer tikka please", LEFT_OUT, "I left it out.")) == []
    talk = offered(visitor, "chicken biryani", diet="jain", allergens=())
    talk(agent.FRIEND)
    talk("actually my friend is vegetarian", "Noted.")
    assert offers(talk("chicken biryani please", LEFT_OUT, "I left it out.")) == [] and talk.cart()["applied_rules"]["diet"] == "veg"


def test_vegetarian_today_is_not_undone(visitor):
    talk = visitor(diet="nonveg", allergens=())
    talk("I am vegetarian today", "Noted.")
    assert offers(talk("chicken biryani please", LEFT_OUT, "I left it out.")) == []
    talk(agent.FRIEND)
    assert talk.cart()["applied_rules"]["diet"] == "veg"


@pytest.mark.parametrize("text", ["I don't eat chicken, what else is good?", "chicken ke alawa kuch bhi", "I hate chicken biryani", "something other than chicken biryani",
                                  "where is my chicken biryani order", "is this non veg?"])
def test_no_treat_for_meat_they_do_not_want(visitor, text):
    assert offers(visitor(diet="veg", allergens=())(text, "All right.")) == []


def test_it_ends_with_the_friends_food_and_with_time(visitor, client, monkeypatch):  # noqa: F811
    def friend():
        return client.get("/api/cart").json()["applied_rules"]["for_friend"]
    talk = offered(visitor, "chicken biryani")
    dish = cards(talk(agent.FRIEND))[0]["dish_id"]
    talk(f"pick {dish} x 1")
    assert friend()
    client.post("/api/cart/items", json={"dish_id": dish, "quantity": 0, "mode": "set"})
    assert not friend()
    talk("chicken biryani", LEFT_OUT, "I left it out.")
    talk(agent.FRIEND)
    assert friend()
    client.get("/api/chat")  # the page is opened again with nothing in the cart
    assert not friend()
    talk("chicken biryani", LEFT_OUT, "I left it out.")
    talk(agent.FRIEND)
    talk(f"pick {dish} x 1")
    later = contract.time.time() + 3 * 3600
    monkeypatch.setattr(contract.time, "time", lambda: later)
    assert not friend() and receipts(talk("review my order")) == ["blocked"]


def pair_from_one_kitchen():
    """A chicken biryani and a veg dish that one open Mumbai kitchen sells."""
    for r in catalog().restaurants.values():
        menu = catalog().menus[r.id]
        meat, veg = (next((d for d in menu if d.veg_type == kind), None) for kind in ("nonveg", "veg"))
        if r.city == "Mumbai" and r.is_open and meat and veg and "Biryani" in meat.name:
            return meat.id, veg.id


def test_it_ends_when_only_their_own_food_is_left(visitor, client):  # noqa: F811
    meat, veg = pair_from_one_kitchen()
    talk = offered(visitor, "chicken biryani", diet="veg", allergens=())
    talk(agent.FRIEND)
    talk(f"pick {meat} x 1")
    assert receipts(talk(f"pick {veg} x 1")) == ["ready"] and talk.cart()["applied_rules"]["for_friend"]
    # said about themselves: the friend's dish is not blocked by it. Said about the friend, it is.
    talk("I am vegetarian, so add something for me too", "All right.")
    assert talk.cart()["applied_rules"]["diet"] == "nonveg" and receipts(talk("review my order")) == ["ready"]
    client.post("/api/cart/items", json={"dish_id": meat, "quantity": 0, "mode": "set"})
    assert talk.cart()["applied_rules"]["diet"] == "veg" and len(talk.cart()["lines"]) == 1
    # an old card for the friend: refused, but the question comes back with its button
    again = talk(f"pick {meat} x 1")
    assert offers(again) and len(talk.cart()["lines"]) == 1
    kitchen = catalog().dishes[meat].restaurant_id
    assert {catalog().dishes[d["dish_id"]].restaurant_id for d in cards(talk(agent.FRIEND))} == {kitchen}


@pytest.mark.parametrize("text", ["yes for my friend, less spicy please", "yes for my friend, two plates", "yes my friend will eat it"])
def test_a_longer_yes_gets_the_button_again(visitor, text):
    talk = offered(visitor, "chicken biryani", diet="veg", allergens=())
    assert offers(talk(text, "All right.")) and not talk.cart()["applied_rules"]["for_friend"]


def test_no_is_not_a_yes_and_a_taste_is_not_a_no(visitor):
    talk = offered(visitor, "chicken biryani", diet="veg", allergens=())
    assert "for your friend" not in said(talk("no, it's not for my friend, something under 300", "All right."))
    assert offers(visitor(diet="veg", allergens=())("chicken biryani for my friend, not too spicy", LEFT_OUT, "I left it out."))


def test_a_bare_yes_shows_the_button_again(visitor):
    talk = offered(visitor, "chicken biryani", allergens=())
    again = talk("yes")
    assert offers(again) and "Tap here" in said(again) and not talk.cart()["applied_rules"]["for_friend"]
    assert cards(talk("it's for my friend")) and talk.cart()["applied_rules"]["for_friend"]


def test_said_at_once_that_it_is_for_a_friend(visitor):
    first = visitor(diet="veg", allergens=())("chicken biryani for my friend", LEFT_OUT, "I left it out.")
    assert "Is it a treat" not in said(first) and "Tap here" in said(first) and offers(first)


@pytest.mark.parametrize("text", ["sirf veg chahiye", "pure veg please", "veg only please", "wo shakahari hai", "वो शाकाहारी है", "she is vegetarian too",
                                  "no it is not for a friend, it is for me", "forget my friend, i will eat alone", "something for me now, a chicken dish", "mere liye hai"])
def test_friend_mode_ends_or_tightens_when_they_say_so(visitor, text):
    talk = offered(visitor, "chicken biryani", diet="veg", allergens=())
    talk(agent.FRIEND)
    talk(text, "All right.")
    assert talk.cart()["applied_rules"]["diet"] == "veg"


@pytest.mark.parametrize("text", ["ande chalenge", "main anda khata hoon", "I eat eggs", "eggs are fine"])
def test_eating_eggs_is_no_wish_for_a_friend(visitor, text):
    assert offers(visitor(diet="veg", allergens=())(text, "Noted.")) == []


def test_the_sentence_without_a_question_keeps_the_receipt(visitor):
    talk = visitor(diet="nonveg", allergens=())
    dish = cards(talk("show me chicken biryani options"))[0]["dish_id"]
    talk(f"pick {dish} x 1")
    assert receipts(talk(agent.FRIEND)) == ["ready"]
    talk("yes")
    assert len(talk.orders()) == 1


def test_the_answer_keeps_the_language_of_the_question(visitor):
    talk = visitor(diet="veg", allergens=())
    talk("kuch meetha dikhao", "Yahan meetha nahi hai.")
    assert offers(talk("chicken biryani", LEFT_OUT, "Nahi mila."))[0]["label"] == "Haan, dost ke liye hai"
    assert "friend mode on hai" in said(talk(agent.FRIEND))


@pytest.mark.parametrize("diet", ["veg", "jain"])
def test_a_diet_that_only_a_model_named_does_not_hide_the_question(visitor, diet):
    first = visitor()("chicken biryani please", [("search_restaurants", {"query": "chicken biryani", "diet": diet})], "I left it out.")
    assert offers(first)  # seen on the live site: the model said "veg" for a Jain user


def test_the_question_is_not_asked_twice(visitor):
    first = visitor()("chicken biryani please", LEFT_OUT, "That is not Jain. Is it a treat for a friend? 🤝")
    assert offers(first) and said(first).count("🤝") == 1
