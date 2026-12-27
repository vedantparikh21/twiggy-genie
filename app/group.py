"""Group orders: one cart, many contracts.

The user shares a link. Each friend says what they eat and what they are allergic to, and picks their own dishes from the
kitchen in the cart, without an account. Every dish is checked for the person who eats it. The user's own allergies hold
for the whole order, and so does a diet said for this order.

Only the user sees the address and the receipt, and only they can say yes. A friend's change voids the receipt, so nothing
slips in after the yes. A friend's name is text from a stranger: tools and models only ever see "Friend 1".
"""
import secrets
from datetime import timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import accounts, auth, config, geo, schemas
from .catalog import catalog
from .contract import Refusal, close_group, load_cart, rules_for, void_confirmations
from .db import Group, GroupMember, Order, Session, User, now
from .guard import Rules, allergen_violations, blocked_reasons, diet_violation, named_after, normalise_diet, read_allergens, stricter_diet


class Friend(BaseModel):
    """What a friend tells us when they open the link."""
    model_config = {"extra": "forbid"}
    name: str = Field(min_length=1, max_length=20, pattern=r"^[^\x00-\x1f]*[^\x00-\x20][^\x00-\x1f]*$")
    diet: str
    allergens: accounts.Allergens = []


class Pick(BaseModel):
    model_config = {"extra": "forbid"}
    dish_id: accounts.Word
    quantity: int = Field(ge=0, le=config.MAX_QUANTITY)  # the new amount; 0 takes the dish out


# ---------------------------------------------------------------- used by the cart

def open_group(s, user) -> Group | None:
    return s.scalars(select(Group).where(Group.user_id == user.id, Group.closed_at.is_(None))).first()


def friends_in(s, user) -> list[GroupMember]:
    """Everyone who joined the group order that is open now, in the order they came."""
    return list(s.scalars(select(GroupMember).join(Group, Group.code == GroupMember.code).where(
        Group.user_id == user.id, Group.closed_at.is_(None), GroupMember.removed.is_(False)).order_by(GroupMember.number)))


def _expired(group: Group) -> bool:
    return group.opened_at < now() - timedelta(hours=config.GROUP_HOURS)


def label(friend: GroupMember) -> str:
    return f"Friend {friend.number}"


def rules_of(friend: GroupMember, user, cart) -> Rules:
    """The friend's own rules, plus what must hold for everybody."""
    mine = rules_for(user, cart)
    return Rules(diet=stricter_diet(friend.diet, cart.rules.get("everyone")),  # "only Jain food today", see contract.pin
                 allergens=mine.allergens | set(friend.allergens), untracked=mine.untracked | set(friend.untracked))


def lines_of(friend: GroupMember) -> list[schemas.CartLine]:
    return [schemas.CartLine.of(catalog().dishes[dish_id], quantity, label(friend)) for dish_id, quantity in friend.items.items()]


def check(friend: GroupMember, user, cart) -> list[schemas.Check]:
    """This friend's lines of the receipt."""
    rules, dishes = rules_of(friend, user, cart), [catalog().dishes[i] for i in friend.items]
    if not dishes:
        return []
    bad = sorted({d.name for d in dishes if diet_violation(d, rules.diet) or allergen_violations(d, rules.allergens) or named_after(d, rules.untracked)})
    fits = ", ".join([rules.diet, *(f"no {a}" for a in sorted(friend.allergens))])
    out = [schemas.Check(rule="friend", passed=not bad, detail=f"{label(friend)}: " + (
        f"not safe for them or for this order: {', '.join(bad)}" if bad else f"every dish fits ({fits})"))]
    if friend.untracked:
        out.append(schemas.Check(rule="friend_allergy", passed=False, severity="approval", detail=(
            f"{label(friend)} has an allergy that the menu data does not track, so please ask them if these dishes are fine")))
    return out


# ---------------------------------------------------------------- the user's side

def start(user) -> dict:
    """Open the cart for friends, or return the link that is open already."""
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        group = open_group(s, user)
        if group is None:
            if not cart.items:
                raise Refusal("EMPTY_CART", "Add a dish first, so your friends know which kitchen you are ordering from.")
            group = Group(code=secrets.token_urlsafe(12), user_id=user.id)
            s.add(group)
        group.opened_at = now()  # tapping the button again keeps an old link alive
        return {"code": group.code}


def status(user) -> dict:
    """For the user's own page only: here the friends have names."""
    with Session() as s:
        group = open_group(s, user)
        return {"code": group.code if group else None, "expired": bool(group) and _expired(group), "names": {label(f): f.name for f in friends_in(s, user)}}


def stop(user) -> None:
    with Session.begin() as s:
        load_cart(s, user, lock=True).approval_hash = None
        void_confirmations(s, user)
        close_group(s, user)


def remove(user, number: int) -> None:
    """The user takes a friend out, dishes and all. The key they had stops working. Whoever still has the link can join
    again as somebody new; to keep a stranger out, the user ends the group order."""
    with Session.begin() as s:
        load_cart(s, user, lock=True).approval_hash = None
        void_confirmations(s, user)
        for friend in friends_in(s, user):
            if friend.number == number:
                friend.items, friend.removed = {}, True


# ---------------------------------------------------------------- the friend's side

def _find(s, code: str) -> tuple[Group, User]:
    group = s.get(Group, code)
    if group is None:
        raise Refusal("NO_SUCH_GROUP", "This link does not lead to a group order. Please ask your friend for a new one.")
    return group, s.get(User, group.user_id)


def _me(s, group: Group, key: str | None) -> GroupMember | None:
    friend = s.get(GroupMember, auth.digest(key)) if key else None
    return friend if friend and friend.code == group.code and not friend.removed else None


def _must_be_open(group: Group) -> None:
    if group.closed_at or _expired(group):
        raise Refusal("GROUP_CLOSED", "This group order is closed, so nothing can be changed any more.")


def join(code: str, body: Friend) -> dict:
    """Returns the friend's key. It is stored hashed, like every other key, and only opens this one group order."""
    diet, (tracked, untracked) = normalise_diet(body.diet), read_allergens(body.allergens)
    with Session.begin() as s:
        group, user = _find(s, code)
        load_cart(s, user, lock=True)  # joins, picks and the order itself take turns
        s.refresh(group)
        _must_be_open(group)
        joined = s.scalar(select(func.count()).select_from(GroupMember).where(GroupMember.code == code))  # removed friends too: a number is never used twice
        if len(friends_in(s, user)) >= config.GROUP_SIZE or joined >= 5 * config.GROUP_SIZE:
            raise Refusal("GROUP_FULL", f"This group order is full: {config.GROUP_SIZE} friends have joined.")
        key = secrets.token_urlsafe(24)
        s.add(GroupMember(key_hash=auth.digest(key), code=code, number=joined + 1, name=" ".join(body.name.split()), diet=diet,
                          allergens=sorted(tracked), untracked=sorted(untracked), items={}))
        return {"key": key}


def pick(code: str, key: str | None, body: Pick) -> dict:
    with Session.begin() as s:
        group, user = _find(s, code)
        cart = load_cart(s, user, lock=True)
        s.refresh(group)
        _must_be_open(group)
        friend = _me(s, group, key)
        if friend is None:
            raise Refusal("NOT_IN_GROUP", "You are not part of this group order any more.")
        items = dict(friend.items)
        if body.quantity == 0:
            items.pop(body.dish_id, None)
        else:
            dish, kitchen = catalog().dishes.get(body.dish_id), catalog().restaurants.get(cart.restaurant_id)
            if dish is None or kitchen is None or dish.restaurant_id != kitchen.id:
                raise Refusal("UNKNOWN_DISH", "That dish is not on this kitchen's menu.")
            if not geo.open_now(kitchen, user):
                raise Refusal("RESTAURANT_CLOSED", f"{kitchen.name} is closed.")
            if blocked_reasons(dish, rules_of(friend, user, cart)):
                own = blocked_reasons(dish, Rules(friend.diet, frozenset(friend.allergens), frozenset(friend.untracked)))
                # A friend hears their own reasons only. The user's allergies are not theirs to know.
                raise Refusal("BLOCKED_BY_SAFETY_RULE", f"{dish.name} {'; '.join(own) or 'does not suit a diet or an allergy in this group'}.")
            items[body.dish_id] = body.quantity
        friend.items, cart.approval_hash = items, None
        void_confirmations(s, user)  # the user has not seen this change, so an earlier receipt no longer counts
    return see(code, key)


def see(code: str, key: str | None) -> dict:
    """What a friend may know: the kitchen, their own dishes and how far the order is. Never the user's name, address or allergies."""
    from .orders import status_of
    with Session() as s:
        group, user = _find(s, code)
        cart, friend = load_cart(s, user), _me(s, group, key)
        order = s.get(Order, group.order_id) if group.order_id else None
        closed = not order and bool(group.closed_at or _expired(group))  # then the cart is private again, its kitchen too
        kitchen = None if closed else catalog().restaurants.get(order.restaurant_id if order else cart.restaurant_id)
        out = {"state": "ordered" if order else "closed" if group.closed_at else "expired" if closed else "open" if kitchen else "waiting",
               "restaurant_name": kitchen.name if kitchen else None, "cuisine": kitchen.cuisine if kitchen else None,
               "order_status": status_of(order) if order else None, "you": None, "menu": [], "left_out": 0}
        if friend is None:
            return out
        lines = lines_of(friend)
        out["you"] = {"name": friend.name, "diet": friend.diet, "allergens": friend.allergens, "cannot_check": friend.untracked,
                      "lines": [line.model_dump(exclude={"friend"}) for line in lines], "total": sum(x.line_total for x in lines)}
        if out["state"] == "open":
            rules, dishes = rules_of(friend, user, cart), catalog().menus[kitchen.id]
            safe = [d for d in dishes if not blocked_reasons(d, rules)]
            cheapest = {d.name: d for d in sorted(safe, key=lambda d: -d.price)}  # one dish can be listed twice at two prices
            out["left_out"] = len({d.name for d in dishes} - set(cheapest))
            out["menu"] = [{"dish_id": d.id, "name": d.name, "price": d.price, "veg_type": d.veg_type, "spice_level": d.spice_level,
                            "allergens": d.allergens} for d in sorted(cheapest.values(), key=lambda d: d.name)]
        return out
