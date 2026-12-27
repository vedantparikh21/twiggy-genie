"""Moving to another city. Food does not cross cities, so the cart stays behind, but the wish comes along:
Genie offers the nearest open kitchen here that has the same dishes, or something close, and asks first."""
import re

from sqlalchemy import select

from . import agent, config, contract, geo, group, orders, reminders, search
from .catalog import catalog
from .db import Reminder, Session
from .guard import blocked_reasons, diet_violation

_SIZES = {"veg", "special", "regular", "large", "combo"}
_KIN = {"biryani": "rice", "khichdi": "rice"}  # no biryani here? A rice dish is the closest thing


def _plain(name: str) -> str:
    return re.sub(r"\s*\(.*\)$", "", name)


def _closest(old, menu, rules, cheapest: bool = False):
    """(how close, dish): 2 is the same dish, 1 shares a word with it ("Paneer Biryani" and "Paneer Tikka")."""
    words, found = search._words(_plain(old.name)) - _SIZES, []
    words |= {_KIN[w] for w in words if w in _KIN}
    for d in menu:
        shared = len(words & search._words(_plain(d.name)))
        same = _plain(d.name) == _plain(old.name)
        if not (same or shared) or old.veg_type == "veg" != d.veg_type or blocked_reasons(d, rules):
            continue
        found.append((2 if same else 1, shared, d.name == old.name and not cheapest,
                      -d.price if cheapest else -abs(d.price - old.price), d.id, d))
    return (max(found)[0], max(found)[-1]) if found else (0, None)


def _best_kitchen(user, wanted: list[tuple], rules, said: dict, open_only: bool = True):
    """One order comes from one restaurant: the one that covers most of the old cart, then the nearest."""
    best = None
    for r in catalog().restaurants.values():
        if r.city != user.city or not r.is_open or open_only and not geo.open_now(r, user):
            continue
        travel, limit = geo.travel_minutes(r, user), said.get("max_total", float("inf"))
        menu = [d for d in catalog().menus[r.id] if travel + d.prep_minutes <= said.get("max_eta_minutes", float("inf"))]
        for cheapest in (False, True):  # the size and price they had; if that breaks their price limit, the cheapest
            matches = [(*_closest(old, [d for d in menu if d.price * q <= limit], rules, cheapest), old, q) for old, q in wanted]
            kept = [match for match in matches if match[1]]
            total = sum(d.price * q for _, d, _, q in kept)
            if total <= limit:
                break
        while total > limit:  # still too much together: leave out the least similar, then the dearest
            kept.remove(out := min(kept, key=lambda m: (m[0], -m[1].price * m[3])))
            total -= out[1].price * out[3]
        if not kept:
            continue
        eta = travel + max(d.prep_minutes for _, d, _, _ in kept)
        score = (sum(close for close, *_ in kept), -travel, r.rating)
        if best is None or score > best[0]:
            best = score, r, kept, total, eta
    return best


def _offer(user, wanted: list[tuple], ordered: bool) -> tuple[str, list[dict]]:
    """What to say about the old dishes, and what to put in the cart if the answer is yes."""
    rules, said = contract.remember(user)
    if ordered:  # placing it cleared the diet said for it, so keep to the strictest diet that all its dishes fit
        rules = rules.tighten(diet=next(x for x in ("jain", "veg", "eggetarian", "nonveg")
                                        if not any(diet_violation(old, x) for old, _ in wanted)))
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
        text += f" No match there within your rules for {', '.join(missing)}."
    amounts = {}  # two old dishes can have the same match here
    for _, d, _, q in kept:
        amounts[d.id] = amounts.get(d.id, 0) + q
    if max(amounts.values()) > config.MAX_QUANTITY:
        return f"{r.name} here has something like it, but I can add at most {config.MAX_QUANTITY} of one dish. What would you like?", []
    return f"{text} Shall I put it in your cart?", [{"dish_id": x, "quantity": q} for x, q in amounts.items()]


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
    shared = group.status(before)
    contract.leave_cart(after)
    chat = agent.load_chat(after)
    dishes = catalog().dishes
    running = [o for o in orders.list_orders(after) if o.status not in ("DELIVERED", "CANCELLED")
               and catalog().restaurants[dishes[o.lines[0].dish_id].restaurant_id].city != after.city]
    text, wanted = [f"Welcome to {after.city}! 🛵"], [(dishes[x.dish_id], x.quantity) for x in cart.lines]
    if wanted or cart.friends:
        text.append(f"Your {before.city} cart could not make the trip.")
    if shared["code"] and not shared["expired"]:
        text.append(f"The group order has ended too. For {after.city}, share a new link.")
    for o in running:
        text.append(f"Your order from {o.restaurant_name} is still going to {o.delivery_address.removesuffix(' (default)')}."
                    + (" Cancel it below if you no longer need it." if o.status != "OUT_FOR_DELIVERY" else ""))
    if (pending := chat["pending"] or {}).get("offer") and not pending.get("ordered"):  # moved twice in a row: the same wish
        wanted = wanted or [(dishes[x["dish_id"]], x["quantity"]) for x in pending["offer"]]
    ordered = not wanted and bool(running)
    wanted = wanted or [(dishes[x.dish_id], x.quantity) for o in running[:1] for x in o.lines if not x.friend]
    if before.address and not after.address:
        text.append(f"I will deliver to the city centre until you add your {after.city} address in your profile.")
    if gone := _drop_reminders(after):
        text.append(f"I stopped watching for {', '.join(gone)}: no kitchen here sells it.")
    offer = []
    if wanted:
        said, offer = _offer(after, wanted, bool(running))
        text.append(said)
    chat["messages"] = [*chat["messages"], {"role": "assistant", "content": " ".join(text)}]
    chat["shown"], chat["pending"] = [], {"offer": offer, "ordered": ordered} if offer else None  # an old receipt must not stay armed
    agent.save_chat(after, chat)
    return {"text": " ".join(text), "offer": bool(offer),
            "can_cancel": [{"order_id": o.order_id, "restaurant_name": o.restaurant_name} for o in running if o.status != "OUT_FOR_DELIVERY"]}
