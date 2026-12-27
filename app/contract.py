"""The wish contract: what the user said about THIS order, on top of their profile.

It lives on the cart row, so every door (web chat, REST, MCP) shares one copy.
Safety clauses (diet, allergies) only ever get stricter until the order is placed.
Limits (price, time) can be tightened by anyone, but raised only by the user.
One order can be for a friend: then the user's own diet is a warning, not a wall. Only the user can
say so, by a tap on the website, and it ends with that order. Allergies hold for every order.
"""
import time

from sqlalchemy import update

from . import config, schemas
from .db import Cart, Confirmation, Group, Session, now
from .catalog import catalog
from .guard import Rules, diet_violation, normalise_diet, read_allergens, stricter_diet

LIMITS = ("max_total", "max_eta_minutes")
HEALTH = ("allergens", "untracked")


class Refusal(Exception):
    """A request we turn down, with a code a program can read and a hint a model can follow."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def __str__(self) -> str:
        return f"{self.code}: {self.message} {self.hint}".strip()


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


def close_group(s, user, order_id: str | None = None) -> None:
    """The group order ends: it was placed, or the user started over. See group.py."""
    s.execute(update(Group).where(Group.user_id == user.id, Group.closed_at.is_(None)).values(closed_at=now(), order_id=order_id))


def rules_for(user, cart: Cart) -> Rules:
    said = cart.rules
    return Rules(diet=stricter_diet("nonveg" if is_for_friend(said) else user.diet, said.get("diet")),
                 allergens=frozenset([*user.allergens, *said.get("allergens", [])]),
                 untracked=frozenset([*(user.untracked_allergens or []), *said.get("untracked", [])]))


def is_for_friend(said: dict) -> bool:
    return said.get("for_friend", 0) > time.time() - config.FRIEND_HOURS * 3600


def pin(cart: Cart, *, diet=None, allergens=(), max_total=None, max_eta_minutes=None,
        user_said: bool = False, own_diet: str = "", about_me: bool = False) -> dict:
    """Add clauses. Returns the limits a tool tried to raise, which are NOT applied.

    `user_said` is True only when our own code read the number in the user's message."""
    said, raised = dict(cart.rules), {}
    echo = diet and own_diet and stricter_diet(normalise_diet(diet), own_diet) == own_diet and not user_said
    if diet and not echo and not (is_for_friend(said) and normalise_diet(diet) == own_diet and about_me):
        # In an order for a friend, "I am vegetarian" is about the user, and a model may echo the profile's diet or a looser one: neither
        # blocks the friend's dish. "Only veg please" and "she is vegetarian" do.
        said["diet"] = stricter_diet(normalise_diet(diet), said.get("diet"))
        if own_diet and normalise_diet(diet) != own_diet:  # "I'm vegetarian" is about them. "Only Jain food today" is about the order
            said["everyone"] = stricter_diet(normalise_diet(diet), said.get("everyone"))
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
            pin(cart, own_diet=user.diet, **clauses)
        return rules_for(user, cart), dict(cart.rules)


def drop_limit(user, name: str) -> None:
    """The user tapped the x on a limit. Safety clauses have no x."""
    if name not in (*LIMITS, "for_friend"):
        raise ValueError(f"Only {' and '.join(LIMITS)} can be dropped.")
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        cart.rules = {k: v for k, v in cart.rules.items() if k != name}
        void_confirmations(s, user)


def for_friend(user) -> tuple[Rules, dict]:
    """The user tapped "it's for a friend". The caller checks that this is a person's own login, not an assistant's token."""
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        # A diet they said that is not their own ("my friend is jain", "I am vegetarian today") still holds.
        everyone = {"diet": cart.rules["everyone"]} if "everyone" in cart.rules else {}
        cart.rules = {k: v for k, v in cart.rules.items() if k != "diet"} | everyone | {"for_friend": int(time.time())}
        void_confirmations(s, user)
        return rules_for(user, cart), dict(cart.rules)


def own_diet_again(user, cart: Cart) -> None:
    """Nothing in the cart needs the friend exception (any more), so it ends."""
    if "for_friend" in cart.rules and not any(diet_violation(catalog().dishes[i], user.diet) for i in cart.items):
        cart.rules = {k: v for k, v in cart.rules.items() if k != "for_friend"}


def end_friend_order(user) -> None:
    """After the friend's food was taken out, or when the page is opened anew."""
    with Session.begin() as s:
        own_diet_again(user, load_cart(s, user, lock=True))


def clear_cart(user, keep_allergies: bool = False) -> None:
    """Start a new wish: empty cart, empty contract. An assistant can do this too, but the
    allergies it was told about stay: only the user, on the website, can clear those."""
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        if keep_allergies:
            keep_friends(s, user)
        kept = {k: v for k, v in cart.rules.items() if k in HEALTH} if keep_allergies else {}
        cart.items, cart.rules, cart.restaurant_id, cart.approval_hash = {}, kept, None, None
        if not keep_allergies:  # an assistant cannot end a group order, also not while friends are still choosing
            close_group(s, user)
        void_confirmations(s, user)


def leave_cart(user) -> None:
    """The user moved to another city: the food stays behind, what they said about it does not."""
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        cart.rules = {k: v for k, v in cart.rules.items() if k not in ("asked_raise", "for_friend")}
        cart.items, cart.restaurant_id, cart.approval_hash = {}, None, None
        close_group(s, user)
        void_confirmations(s, user)


def keep_friends(s, user) -> None:
    """Friends chose from this kitchen, so an assistant cannot throw their dishes away. The user can, on the website."""
    from .group import friends_in
    if any(f.items for f in friends_in(s, user)):
        raise Refusal("FRIENDS_ARE_ORDERING", "Friends have dishes in this cart.",
                      "Only the user can end the group order, in the cart on the website. Dishes from the same restaurant can still be added.")


def describe(rules: Rules, said: dict) -> schemas.AppliedRules:
    return schemas.AppliedRules(
        diet=rules.diet, excluded_allergens=sorted(rules.allergens),
        unverifiable_allergens=sorted(rules.untracked),
        for_friend=is_for_friend(said), max_total=said.get("max_total"), max_eta_minutes=said.get("max_eta_minutes"))
