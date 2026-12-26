"""Moving to another city. Food does not cross cities, so the cart stays behind, but the wish comes along:
Genie offers the nearest open kitchen here that has the same dishes, or something close, and asks first."""
import re

from sqlalchemy import select

from . import agent, contract, geo, orders, reminders, search
from .catalog import catalog
from .db import Reminder, Session
from .guard import blocked_reasons

_SIZES = {"veg", "special", "regular", "large", "combo"}
_KIN = {"biryani": "rice", "khichdi": "rice"}  # no biryani here? A rice dish is the closest thing


def _plain(name: str) -> str:
    return re.sub(r"\s*\(.*\)$", "", name)


def _closest(old, menu, rules):
    """(how close, dish): 2 is the same dish, 1 shares a word with it ("Paneer Biryani" and "Paneer Tikka")."""
    words, found = search._words(_plain(old.name)) - _SIZES, []
    words |= {_KIN[w] for w in words if w in _KIN}
    for d in menu:
        shared = len(words & search._words(_plain(d.name)))
        same = _plain(d.name) == _plain(old.name)
        if not (same or shared) or old.veg_type == "veg" != d.veg_type or blocked_reasons(d, rules):
            continue
        found.append((2 if same else 1, shared, d.name == old.name, -abs(d.price - old.price), d.id, d))
    return (max(found)[0], max(found)[-1]) if found else (0, None)


def _best_kitchen(user, wanted: list[tuple], rules, said: dict, open_only: bool = True):
    """One order comes from one restaurant: the one that covers most of the old cart, then the nearest."""
    best = None
    for r in catalog().restaurants.values():
        if r.city != user.city or not r.is_open or open_only and not geo.open_now(r, user):
            continue
        matches = [(*_closest(old, catalog().menus[r.id], rules), old, quantity) for old, quantity in wanted]
        kept = [(close, d, old, quantity) for close, d, old, quantity in matches if d]
        if not kept:
            continue
        travel = geo.travel_minutes(r, user)
        total, eta = sum(d.price * q for _, d, _, q in kept), travel + max(d.prep_minutes for _, d, _, _ in kept)
        if total > said.get("max_total", total) or eta > said.get("max_eta_minutes", eta):
            continue
        score = (sum(close for close, *_ in kept), -travel, r.rating)
        if best is None or score > best[0]:
            best = score, r, kept, total, eta
    return best


def _offer(user, wanted: list[tuple]) -> tuple[str, list[dict]]:
    """What to say about the old dishes, and what to put in the cart if the answer is yes."""
    rules, said = contract.remember(user)
    names = " and ".join(dict.fromkeys(_plain(old.name) for old, _ in wanted))
    best = _best_kitchen(user, wanted, rules, said)
    if best is None:
        if later := _best_kitchen(user, wanted, rules, said, open_only=False):
            return f"{later[1].name} here has something like it, but it is asleep now and wakes up at {geo.opening_time(later[1])}.", []
        return f"No kitchen here has anything close to {names} that fits your rules, so tell me what else you fancy.", []
    _, r, kept, total, eta = best
    same = [f"{q} x {d.name}" for close, d, _, q in kept if close == 2]
    near = [f"{q} x {d.name} in place of {_plain(old.name)}" for close, d, old, q in kept if close == 1]
    parts = ([f"the same: {', '.join(same)}"] if same else []) + ([f"something similar: {', '.join(near)}"] if near else [])
    text = f"{r.name} here has {', and '.join(parts)}, for Rs {total} in about {eta} min."
    if missing := [_plain(old.name) for old, _ in wanted if old not in [x[2] for x in kept]]:
        text += f" No match there for {', '.join(missing)}."
    return f"{text} Shall I put it in your cart?", [{"dish_id": d.id, "quantity": q} for _, d, _, q in kept]


def _drop_reminders(user) -> list[str]:
    """A ping for a dish that no kitchen here sells would never come."""
    with Session() as s:
        mine = list(s.scalars(select(Reminder).where(Reminder.user_id == user.id)))
    gone = [x for x in mine if reminders.look(user, x.dish)["state"] == "unsold"]
    for x in gone:
        reminders.stop(user, x.id)
    return [x.dish for x in gone]


def moved(before, after, cart) -> dict:
    """Called after the profile is saved. `cart` is what was in it before. Placed orders are left alone: they are
    cooking for the address they were ordered to, and only the user may cancel them."""
    contract.leave_cart(after)
    chat = agent.load_chat(after)
    dishes = catalog().dishes
    running = [o for o in orders.list_orders(after) if o.status not in ("DELIVERED", "CANCELLED")
               and catalog().restaurants[dishes[o.lines[0].dish_id].restaurant_id].city != after.city]
    text, wanted = [f"Welcome to {after.city}! 🛵"], [(dishes[x.dish_id], x.quantity) for x in cart.lines]
    if wanted:
        text.append(f"Your {before.city} cart could not make the trip.")
    for o in running:
        text.append(f"Your order from {o.restaurant_name} is still going to {o.delivery_address.removesuffix(' (default)')}."
                    + (" Cancel it below if you no longer need it." if o.status != "OUT_FOR_DELIVERY" else ""))
    unanswered = (chat["pending"] or {}).get("offer") or []  # moved twice in a row: the wish is still the same
    wanted = wanted or [(dishes[x["dish_id"]], x["quantity"]) for x in unanswered] or [(dishes[x.dish_id], x.quantity) for o in running[:1] for x in o.lines]
    if before.address and not after.address:
        text.append(f"I will deliver to the city centre until you add your {after.city} address in your profile.")
    if gone := _drop_reminders(after):
        text.append(f"I stopped watching for {', '.join(gone)}: no kitchen here sells it.")
    offer = []
    if wanted:
        said, offer = _offer(after, wanted)
        text.append(said)
    chat["messages"] = [*chat["messages"], {"role": "assistant", "content": " ".join(text)}]
    chat["shown"], chat["pending"] = [], {"offer": offer} if offer else None  # an old receipt must not stay armed
    agent.save_chat(after, chat)
    return {"text": " ".join(text), "offer": bool(offer),
            "can_cancel": [{"order_id": o.order_id, "restaurant_name": o.restaurant_name} for o in running if o.status != "OUT_FOR_DELIVERY"]}
