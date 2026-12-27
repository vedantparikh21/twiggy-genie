"""Basic mode: Genie without a model, for when every free quota is used up.

It handles plain one-line wishes through the same MCP tools, and says what it is."""
import re

from . import search
from .catalog import catalog
from .hindi import to_latin
from .wish import Wish, read, sets_quantity

NOTE = "(Basic mode: my AI model is resting, so short, plain wishes work best.) "
_CUISINES = {"chinese": "Chinese", "south indian": "South Indian", "north indian": "North Indian",
             "street food": "Street Food", "healthy": "Healthy", "light": "Healthy", "seafood": "Seafood",
             "dessert": "Desserts", "sweet": "Desserts", "meeth": "Desserts", "mithai": "Desserts"}
# "no peanuts, a dosa": what follows "no" is unwanted only up to the next pause or request.
_AVOIDED = re.compile(r"\b(?:no|not|without|allergic to|avoid|bina)\b.*?(?=[,.;!?]|\b(?:but|get|give|want|please|under|order|add)\b|$)")
_REMOVE = re.compile(r"\b(?:remove|cancel|delete|drop|hatao|hata do|nahi chahiye|(?:don'?t|do not) want)\b")

# "Don't cancel my order", "I don't want to remove it", "cancel mat karo": the opposite of a request.
KEEP = re.compile(r"\b(?:don'?t|do not|never|not)\s+(?:(?:want|you|to|please|ever)\s+)*(?:cancel|remove|delete|drop)\b.*?(?=[,.;!?]|\b(?:but|and|just)\b|$)"
                  r"|\b(?:(?:my|the|mera|meri) )?(?:order )?(?:cancel|remove|delete|drop) (?:mat|na|nahi|nahin)\b(?: kar\w*)?(?! hu[ai])")


# "Did you cancel my order?", "order cancel ho gaya?", "cancel kyon hua?" ask about an order. They are not a request.
_ASKS_IF_CANCELLED = re.compile(r"^\s*(?:why|when|did|was|has|have|is (?:my|the|it))\b[^,.;!?]*\bcancel"
                                r"|\b(?:kyu|kyun|kyon|kab) cancel (?:ho|hua|hui|kiya)\b"
                                r"|\bcancel (?:kyu|kyun|kyon|kab|ho ga\w+|hua|hui|hai)\b")


def dish_words(text: str) -> str:
    """The words of a message that appear in dish names."""
    known = {w for d in catalog().dishes.values() for w in search._words(d.name)} - {"veg", "special", "regular", "large", "combo"}
    words = [w for w in re.findall(r"[a-z]+", to_latin(text.lower())) if w.rstrip("s") in known]
    return " ".join(dict.fromkeys(words))


def wanted_words(text: str) -> str:
    """The dish words of what someone wants: "khichdi, no peanuts" -> "khichdi"."""
    avoided = search._words(" ".join(read(text).allergens))
    return " ".join(w for w in dish_words(_AVOIDED.sub(" ", to_latin(text.lower()))).split() if w.rstrip("s") not in avoided)


def cuisine_in(text: str) -> str | None:
    return next((c for word, c in _CUISINES.items() if re.search(rf"\b{word}", to_latin(text.lower()))), None)


async def reply(turn, user, text: str, wish: Wish) -> str:
    t, kept = KEEP.subn(" ", to_latin(text.lower().replace("’", "'")))
    if re.search(r"\b(?:track|status|where(?:'s| is))\b.*\border\b|\border kahan\b", t) or _ASKS_IF_CANCELLED.search(t):
        ok, order = await turn.call("track_order")
        return NOTE + (f"Order {order['order_id']} is {order['status'].replace('_', ' ').lower()}." if ok
                       else "You have no orders yet.")

    _, cart = await turn.call("view_cart")
    if re.search(r"\bcancel\b.*\border\b|\border cancel\b", t):
        return NOTE + await _cancel(turn, cart)
    if _REMOVE.search(t):
        words = search._words(dish_words(t))
        line = next((x for x in cart["lines"] if words and words <= search._words(x["name"])), None)
        if line:
            ok, data = await turn.add(dish_id=line["dish_id"], quantity=0, mode="set")
            if ok and not turn.preview:
                return NOTE + f"Removed {line['name']}. Your cart is empty now."
            return NOTE + verdict(ok, data, f"Removed {line['name']}")
        if not wish.clauses():  # "I don't want peanuts, get me a dosa" goes on below
            return NOTE + "I could not find that in your cart. You can also change it with the - button in the cart."

    exact, similar, _ = search._named_restaurants(t, user.city)
    words = wanted_words(t)
    cuisine = cuisine_in(t)
    if re.match(r"\s*(?:is|are|does|do you|was|why|how)\b", t):
        return NOTE + "I can't answer questions in this mode, but every dish shows its price, spice and time. What shall I find for you?"

    if kept and words and any(search._words(words) <= search._words(x["name"]) for x in cart["lines"]) \
            and not re.search(r"\b(?:add|more|another|extra|get|give|want|aur|chahiye)\b", t):  # "dosa cancel mat karo"
        return NOTE + "All right, I have not cancelled or removed anything."
    if wish.quantity and not (exact or words or cuisine):
        if cart["friends"] and not cart["lines"]:
            return NOTE + "Only your friends can change their dishes. What would you like for yourself?"
        if not cart["lines"]:
            return NOTE + "Your cart is empty. What would you like, and how many?"
        more = re.search(r"\b(?:more|another|extra|aur)\b", t)
        ok, data = await turn.add(dish_id=cart["lines"][-1]["dish_id"], quantity=wish.quantity, mode="add" if more else "set")
        return NOTE + verdict(ok, data, f"Added {wish.quantity} more" if more else f"Changed it to {wish.quantity}")
    if not (exact or similar or words or cuisine or wish.clauses() or wish.min_spice or wish.max_spice):
        if cart["restaurant_id"] and re.search(r"\b(?:yes|ok|okay|sure|haan|ji|order|place|confirm|mangwa\w*)\b", t) \
                and not re.search(r"\b(?:no|not|nahi|nahin|mat|wait)\b|n't\b", t):  # shows the receipt again; the next yes orders it
            return NOTE + verdict(*await turn.call("preview_order"), "Here is your order")
        if kept:
            return NOTE + "All right, I have not cancelled or removed anything."
        return NOTE + "Happy to help! What are you in the mood for: a dish, a cuisine or a price?"

    quantity = wish.quantity or 1
    place = " ".join(re.findall(r"[a-z]+ [a-z]+ \d+", exact[0].name.lower())) if len(exact) == 1 else ""
    filters = {"query": t if similar and not exact else f"{words} {place}".strip() or None, "cuisine": cuisine if not words else None,
               "max_price": wish.max_total // quantity if wish.max_total else None,
               "max_eta_minutes": wish.max_eta_minutes, "min_spice": wish.min_spice, "max_spice": wish.max_spice}
    filters = {k: v for k, v in filters.items() if v is not None}
    found = {"results": []}
    if cart["restaurant_id"] and words and not (exact or similar):  # one cart, one restaurant: look there first
        ok, found = await turn.call("search_restaurants", **{**filters, "query": f"{words} {cart['restaurant_name'].lower()}"})
        found = found if ok else {"results": []}
    if not found["results"]:
        ok, found = await turn.call("search_restaurants", **filters)
        if not ok:
            return NOTE + "That search did not work. Could you put it another way?"
    if similar and not exact:
        return NOTE + found["notes"][-1].replace("would the user like", "would you like")
    if not found["results"]:
        nearest = f" Closest I can do: {found['nearest'][0]['change']}, e.g. {found['nearest'][0]['example']}." if found["nearest"] else ""
        notes = " ".join(n for n in found["notes"] if n.startswith(("All ", "No open", "No restaurant", "No menu", "Every restaurant")) or " has no match " in n or " is closed right now" in n)
        if any(n.startswith("No restaurant in") for n in found["notes"]):  # on no menu in this city
            return NOTE + f"I looked under every lid in {user.city}, but {words or 'that'} is not on any menu here, sorry!{nearest}"
        return NOTE + f"I found nothing that fits. {notes}{nearest}"
    hit = found["results"][0]
    dish = hit["dishes"][0]
    if cart["restaurant_id"] not in (None, hit["restaurant_id"]):
        return NOTE + (f"{dish['name']} is at {hit['name']}, but your cart is from {cart['restaurant_name']}, and one order comes from "
                       "one restaurant. Order this cart first, or tap New wish to start again.")
    ok, data = await turn.add(dish_id=dish["dish_id"], quantity=min(quantity, 20), mode="set" if sets_quantity(t) else "add")
    return NOTE + verdict(ok, data, f"I picked {quantity} x {dish['name']} from {hit['name']}")


async def _cancel(turn, cart) -> str:
    if cart["restaurant_id"]:
        return "Nothing in your cart is ordered yet. Use the - button to remove a dish, or New wish to empty the cart."
    ok, order = await turn.call("track_order")
    if not ok:
        return "You have no orders to cancel."
    ok, answer = await turn.call("cancel_order", order_id=order["order_id"])
    return f"Order {order['order_id']} is cancelled." if ok else f"I could not cancel it: {_plain(answer)}"


def _plain(refusal) -> str:
    """"Error executing tool x: CODE: Message. Hint." -> "Message." The hint is for assistants, not people."""
    return re.split(r"(?<=\.)\s", str(refusal).split(": ", 2)[-1])[0]


def verdict(ok: bool, data, done: str) -> str:
    if not ok:
        return "I could not do that: " + _plain(data)
    if data["status"] == "ready":
        return f"{done}. Please check the receipt and say yes to order."
    problems = "; ".join(c["detail"] for c in data["checks"] if not c["passed"] and c["severity"] != "warning")
    return f"{done}, but {problems}. Say yes if that is OK, or tell me what to change."
