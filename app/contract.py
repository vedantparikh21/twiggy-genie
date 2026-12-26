"""The wish contract: what the user said about THIS order, on top of their profile.

It lives on the cart row, so every door (web chat, REST, MCP) shares one copy.
Safety clauses (diet, allergies) only ever get stricter until the order is placed.
Limits (price, time) can be tightened by anyone, but raised only by the user.
"""
from sqlalchemy import update

from . import schemas
from .db import Cart, Confirmation, Session, now
from .guard import Rules, normalise_diet, read_allergens, stricter_diet

LIMITS = ("max_total", "max_eta_minutes")
HEALTH = ("allergens", "untracked")


def load_cart(s, user, lock: bool = False) -> Cart:
    """`lock` makes parallel changes to one cart wait for each other (Postgres)."""
    cart = s.get(Cart, user.id, with_for_update=lock)
    if cart is None:
        cart = Cart(user_id=user.id, items={}, rules={})
        s.add(cart)
    return cart


def void_confirmations(s, user) -> None:
    s.execute(update(Confirmation).where(
        Confirmation.user_id == user.id, Confirmation.used_at.is_(None)).values(used_at=now()))


def rules_for(user, cart: Cart) -> Rules:
    said = cart.rules
    return Rules(diet=stricter_diet(user.diet, said.get("diet")),
                 allergens=frozenset([*user.allergens, *said.get("allergens", [])]),
                 untracked=frozenset([*(user.untracked_allergens or []), *said.get("untracked", [])]))


def pin(cart: Cart, *, diet=None, allergens=(), max_total=None, max_eta_minutes=None,
        user_said: bool = False) -> dict:
    """Add clauses. Returns the limits a tool tried to raise, which are NOT applied.

    `user_said` is True only when our own code read the number in the user's message."""
    said, raised = dict(cart.rules), {}
    if diet:
        said["diet"] = stricter_diet(normalise_diet(diet), said.get("diet"))
    tracked, untracked = read_allergens(allergens)
    if tracked:
        said["allergens"] = sorted(tracked | set(said.get("allergens", [])))
    if untracked:
        said["untracked"] = sorted(untracked | set(said.get("untracked", [])))
        if len(said["untracked"]) > 20:  # refuse rather than quietly drop one
            raise ValueError("That is too many different allergies for one order.")
    for name, value in zip(LIMITS, (max_total, max_eta_minutes)):
        if value is None or value <= 0:  # models often send 0 for "not given"
            continue
        if user_said or name not in said or value <= said[name]:
            said[name] = value
        else:
            raised[name] = value
    if said != cart.rules:
        cart.rules = said
    return raised


def remember(user, **clauses) -> tuple[Rules, dict]:
    """Pin clauses in their own transaction, so a refusal that follows cannot undo them."""
    clauses = {k: v for k, v in clauses.items() if v}
    with Session.begin() as s:
        cart = load_cart(s, user, lock=bool(clauses))
        if clauses:
            pin(cart, **clauses)
        return rules_for(user, cart), dict(cart.rules)


def drop_limit(user, name: str) -> None:
    """The user tapped the x on a limit. Safety clauses have no x."""
    if name not in LIMITS:
        raise ValueError(f"Only {' and '.join(LIMITS)} can be dropped.")
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        cart.rules = {k: v for k, v in cart.rules.items() if k != name}
        void_confirmations(s, user)


def clear_cart(user, keep_allergies: bool = False) -> None:
    """Start a new wish: empty cart, empty contract. An assistant can do this too, but the
    allergies it was told about stay: only the user, on the website, can clear those."""
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        kept = {k: v for k, v in cart.rules.items() if k in HEALTH} if keep_allergies else {}
        cart.items, cart.rules, cart.restaurant_id, cart.approval_hash = {}, kept, None, None
        void_confirmations(s, user)


def leave_cart(user) -> None:
    """The user moved to another city: the food stays behind, what they said about it does not."""
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        cart.rules = {k: v for k, v in cart.rules.items() if k != "asked_raise"}
        cart.items, cart.restaurant_id, cart.approval_hash = {}, None, None
        void_confirmations(s, user)


def describe(rules: Rules, said: dict) -> schemas.AppliedRules:
    return schemas.AppliedRules(
        diet=rules.diet, excluded_allergens=sorted(rules.allergens),
        unverifiable_allergens=sorted(rules.untracked),
        max_total=said.get("max_total"), max_eta_minutes=said.get("max_eta_minutes"))
