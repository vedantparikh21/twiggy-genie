"""Basic mode: Genie without a model, for when every free quota is used up.

It handles plain one-line wishes through the same MCP tools, and says what it is."""
import re

from . import search
from .catalog import catalog
from .wish import Wish

NOTE = "(Basic mode: my AI model is resting, so short, plain wishes work best.) "
_CUISINES = {"chinese": "Chinese", "south indian": "South Indian", "north indian": "North Indian",
             "street food": "Street Food", "healthy": "Healthy", "light": "Healthy", "seafood": "Seafood",
             "dessert": "Desserts", "sweet dish": "Desserts", "meetha": "Desserts"}


def _dish_words(text: str) -> str:
    known = {w for d in catalog().dishes.values() for w in search._words(d.name)} - {"veg", "special", "regular", "large", "combo"}
    words = [w for w in re.findall(r"[a-z]+", text.lower()) if w.rstrip("s") in known]
    return " ".join(dict.fromkeys(words))


async def reply(turn, user, text: str, wish: Wish) -> str:
    t = text.lower()
    if re.search(r"\b(?:track|status|where(?:'s| is))\b.*\border\b|\border kahan\b", t):
        ok, order = await turn.call("track_order")
        return NOTE + (f"Order {order['order_id']} is {order['status'].replace('_', ' ').lower()}." if ok
                       else "You have no orders yet.")

    if re.search(r"\b(?:remove|cancel|delete|drop|hatao|hata do|nahi chahiye|(?:don'?t|do not) want)\b", t):
        _, cart = await turn.call("view_cart")
        words = search._words(_dish_words(t))
        line = next((x for x in cart["lines"] if words and words <= search._words(x["name"])), None)
        if line is None:
            return NOTE + "I could not find that in your cart. You can also change it with the - button in the cart."
        ok, data = await turn.add(dish_id=line["dish_id"], quantity=0, mode="set")
        if ok and not turn.preview:
            return NOTE + f"Removed {line['name']}. Your cart is empty now."
        return NOTE + verdict(ok, data, f"Removed {line['name']}")

    exact, similar, _ = search._named_restaurants(text, user.city)
    without_avoided = re.sub(r"\b(?:no|without|allergic to|avoid)\b[^.;]*", " ", t)
    words = _dish_words(without_avoided)
    cuisine = next((c for word, c in _CUISINES.items() if word in t), None)
    signal = exact or similar or words or cuisine or wish.clauses() or wish.min_spice or wish.max_spice

    if wish.quantity and not (exact or words or cuisine):
        _, cart = await turn.call("view_cart")
        if not cart["lines"]:
            return NOTE + "Your cart is empty. What would you like, and how many?"
        ok, data = await turn.add(dish_id=cart["lines"][-1]["dish_id"], quantity=wish.quantity, mode="set")
        return NOTE + verdict(ok, data, f"Changed it to {wish.quantity}")
    if not signal:
        return NOTE + "Happy to help! What are you in the mood for: a dish, a cuisine or a price?"

    quantity = wish.quantity or 1
    filters = {"query": text if exact or similar else words or None, "cuisine": cuisine if not words else None,
               "max_price": wish.max_total // quantity if wish.max_total else None,
               "max_eta_minutes": wish.max_eta_minutes, "min_spice": wish.min_spice, "max_spice": wish.max_spice}
    ok, found = await turn.call("search_restaurants", **{k: v for k, v in filters.items() if v is not None})
    if not ok:
        return NOTE + "That search did not work. Could you put it another way?"
    if similar and not exact:
        return NOTE + found["notes"][-1].replace("would the user like", "would you like")
    if not found["results"]:
        nearest = f" Closest I can do: {found['nearest'][0]['change']}, e.g. {found['nearest'][0]['example']}." if found["nearest"] else ""
        return NOTE + "I found nothing that fits. " + " ".join(found["notes"]) + nearest
    hit = found["results"][0]
    dish = hit["dishes"][0]
    ok, data = await turn.add(dish_id=dish["dish_id"], quantity=min(quantity, 20))
    return NOTE + verdict(ok, data, f"I picked {dish['name']} from {hit['name']}")


def verdict(ok: bool, data, done: str) -> str:
    if not ok:
        return "I could not do that: " + str(data).split(": ", 2)[-1]
    if data["status"] == "ready":
        return f"{done}. Please check the receipt and say yes to order."
    problems = "; ".join(c["detail"] for c in data["checks"] if not c["passed"] and c["severity"] != "warning")
    return f"{done}, but {problems}. Say yes if that is OK, or tell me what to change."
