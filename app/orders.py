"""Cart, preview, place, track and cancel. The rules that protect money and
health are enforced here, whatever the model or client says."""
import hashlib
import json
import secrets
from datetime import timedelta

from sqlalchemy import select, update

from . import config, geo, group, schemas
from .accounts import cities_in
from .catalog import catalog
from .contract import (HEALTH, Refusal, clear_cart, close_group, describe, is_for_friend, keep_friends, load_cart, own_diet_again, pin, remember,
                       rules_for, void_confirmations)
from .db import Cart, Confirmation, Order, Session, now
from .guard import allergen_violations, blocked_reasons, diet_violation, named_after


def delivery_address(user) -> str:
    """Always with the city, so a receipt shows where the food is really going."""
    if not user.address:
        return f"{user.city} city centre (default)"
    return user.address if user.city in cities_in(user.address) else f"{user.address}, {user.city}"


def _view(user, cart: Cart, friends=()) -> schemas.CartOut:
    cat = catalog()
    lines = [schemas.CartLine.of(cat.dishes[dish_id], quantity) for dish_id, quantity in cart.items.items()]
    theirs = [line for friend in friends for line in group.lines_of(friend)]
    r = cat.restaurants.get(cart.restaurant_id) if lines or theirs else None
    return schemas.CartOut(
        restaurant_id=r.id if r else None, restaurant_name=r.name if r else None,
        lines=lines, friends=theirs, total=sum(line.line_total for line in lines + theirs),
        eta_minutes=max(cat.dishes[line.dish_id].prep_minutes for line in lines + theirs) + geo.travel_minutes(r, user) if r else None,
        applied_rules=describe(rules_for(user, cart), cart.rules))


def view_cart(user) -> schemas.CartOut:
    with Session.begin() as s:
        return _view(user, load_cart(s, user), group.friends_in(s, user))


def add_to_cart(user, dish_id: str, quantity: int = 1, mode: str = "add",
                replace_cart: bool = False, diet=None, exclude_allergens=(),
                start_new_order: bool = False) -> schemas.CartOut:
    cat = catalog()
    dish = cat.dishes.get(dish_id)
    if dish is None:
        raise Refusal("UNKNOWN_DISH", f"No dish with id {dish_id}.", "Use search_restaurants or get_menu.")
    restaurant = cat.restaurants[dish.restaurant_id]
    if mode not in ("add", "set"):
        raise Refusal("BAD_MODE", "mode must be 'add' or 'set'.")
    if quantity < 0 or (mode == "add" and quantity == 0) or quantity > config.MAX_QUANTITY:
        raise Refusal("BAD_QUANTITY", f"Quantity must be between 1 and {config.MAX_QUANTITY}.",
                      "Use mode='set' with quantity=0 to remove a dish.")

    if diet or exclude_allergens:  # kept even if the dish is refused below
        remember(user, diet=diet, allergens=exclude_allergens)
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        friends = group.friends_in(s, user)
        if start_new_order:  # inside this transaction, so a refusal below leaves the old cart as it was
            keep_friends(s, user)
            # A diet stays too: it may have been said a moment ago, for this new order.
            cart.items, cart.rules = {}, {k: v for k, v in cart.rules.items() if k in ("diet", "everyone", *HEALTH)}
        items = dict(cart.items)

        if quantity == 0:  # removing is always allowed
            if dish_id not in items and (owner := next((group.label(f) for f in friends if dish_id in f.items), None)):
                raise Refusal("FRIENDS_DISH", f"{owner} added that dish.", "Only they, or the user in the cart on the website, can take it out.")
            items.pop(dish_id, None)
        else:
            if restaurant.city != user.city:
                raise Refusal("NOT_DELIVERABLE", f"{restaurant.name} is in {restaurant.city}, not {user.city}.")
            if not geo.open_now(restaurant, user):
                raise Refusal("RESTAURANT_CLOSED", f"{restaurant.name} is closed.", "Pick another restaurant.")
            if reasons := blocked_reasons(dish, rules_for(user, cart)):
                raise Refusal("BLOCKED_BY_SAFETY_RULE", f"{dish.name} {'; '.join(reasons)}.",
                              "Do not retry this dish. Offer a safe alternative.")
            if cart.restaurant_id != restaurant.id:
                keep_friends(s, user)
            if items and cart.restaurant_id != restaurant.id:
                if not replace_cart:
                    other = cat.restaurants[cart.restaurant_id].name
                    raise Refusal("DIFFERENT_RESTAURANT", f"The cart has items from {other}.",
                                  "Ask the user, then retry with replace_cart=true.")
                items = {}
            total_qty = quantity if mode == "set" else items.get(dish_id, 0) + quantity
            if total_qty > config.MAX_QUANTITY:
                raise Refusal("BAD_QUANTITY", f"At most {config.MAX_QUANTITY} of one dish.")
            items[dish_id] = total_qty
            cart.restaurant_id = restaurant.id

        cart.items, cart.approval_hash = items, None
        void_confirmations(s, user)  # any change voids an earlier preview, even if changed back
        return _view(user, cart, friends)


def _fingerprint(user, view: schemas.CartOut, rules: dict, friends=()) -> str:
    """Anything that changes what the user agreed to changes this hash."""
    payload = [user.id, view.restaurant_id, [(x.dish_id, x.quantity, x.unit_price) for x in view.lines],
               view.total, user.address, user.lat, user.lng, rules, user.diet, sorted(user.allergens),
               sorted(user.untracked_allergens), user.budget,
               [(f.number, f.diet, f.allergens, f.untracked, sorted(f.items.items())) for f in friends if f.items]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _checks(user, cart: Cart, view: schemas.CartOut, friends=()) -> list[schemas.Check]:
    """The receipt: one line per clause of the contract, with the evidence."""
    cat, rules, said = catalog(), rules_for(user, cart), cart.rules
    dishes = [cat.dishes[line.dish_id] for line in view.lines]
    restaurant = cat.restaurants[view.restaurant_id]
    checks = []

    def check(rule, passed, detail, severity="hard"):
        checks.append(schemas.Check(rule=rule, passed=passed, detail=detail, severity=severity))

    is_open = geo.open_now(restaurant, user) and restaurant.city == user.city
    check("open", is_open, f"{restaurant.name} is {'open and delivers' if is_open else 'not delivering'} in {user.city}")
    bad = [d.name for d in dishes if diet_violation(d, rules.diet)]
    if not dishes:  # a group order in which the user takes nothing
        pass
    elif bad or not is_for_friend(said):
        check("diet", not bad, f"not {rules.diet}: {', '.join(bad)}" if bad else f"{'each of your dishes' if view.friends else 'every dish'} is {rules.diet}-safe")
    elif not_for_me := sorted({d.name for d in dishes if diet_violation(d, user.diet)}):
        check("diet", False, f"for your friend, not for you: {', '.join(not_for_me)} is not {user.diet}", "warning")
    else:
        check("diet", True, f"every dish is {user.diet}-safe, for you and your friend")
    for friend in friends:
        checks.extend(group.check(friend, user, cart))
    everything = dishes + [cat.dishes[line.dish_id] for line in view.friends]  # the user's allergies hold for the whole order
    bad = [d.name for d in everything if allergen_violations(d, rules.allergens) or named_after(d, rules.untracked)]
    check("allergens", not bad, f"unsafe: {', '.join(bad)}" if bad else
          f"free of {', '.join(sorted(rules.allergens))}" if rules.allergens else "no tracked allergies listed")
    if (limit := said.get("max_total")) is not None:
        check("price_limit", view.total <= limit, f"Rs {view.total} against your limit of Rs {limit}")
    if (limit := said.get("max_eta_minutes")) is not None:
        check("delivery_time", view.eta_minutes <= limit, f"{view.eta_minutes} min against your limit of {limit} min")
    if rules.untracked:
        words = ", ".join(sorted(rules.untracked))
        check("unverified_allergy", False, f"the menu data does not track {words}, so nobody can promise "
              "these dishes are free of it", "approval")
    if view.total > config.LARGE_ORDER_LIMIT:
        check("large_order", False, f"Rs {view.total} is above Rs {config.LARGE_ORDER_LIMIT}", "approval")
    if view.total > user.budget:
        check("usual_budget", False, f"Rs {view.total} is above your usual budget of Rs {user.budget}", "warning")
    return checks


def _allow_raised_limits(checks: list[schemas.Check], view: schemas.CartOut, raised: dict) -> None:
    """A tool asked for a higher limit than the user gave. That is the user's call, so a
    failed limit becomes a question instead of a flat no."""
    for name, rule, actual in (("max_total", "price_limit", view.total),
                               ("max_eta_minutes", "delivery_time", view.eta_minutes)):
        for check in checks:
            if check.rule == rule and not check.passed and actual <= raised.get(name, -1):
                check.severity = "approval"
                check.detail += f"; going up to {raised[name]} needs your OK"


def preview_order(user, max_total=None, max_eta_minutes=None, diet=None,
                  exclude_allergens=(), approved_total=None) -> schemas.PreviewOut:
    with Session.begin() as s:
        cart = load_cart(s, user, lock=True)
        friends = group.friends_in(s, user)
        if not cart.items and not any(f.items for f in friends):
            raise Refusal("EMPTY_CART", "The cart is empty.", "Add a dish first.")
        raised = pin(cart, max_total=max_total, max_eta_minutes=max_eta_minutes,
                     diet=diet, allergens=exclude_allergens, own_diet=user.diet)
        own_diet_again(user, cart)
        if raised:  # remembered as a request, so the follow-up call need not repeat it
            cart.rules = cart.rules | {"asked_raise": raised}
        raised = cart.rules.get("asked_raise", {})
        view = _view(user, cart, friends)
        checks = _checks(user, cart, view, friends)
        _allow_raised_limits(checks, view, raised)
        address = delivery_address(user)

        def result(status, next_step, confirmation_id=None):
            return schemas.PreviewOut(
                status=status, confirmation_id=confirmation_id,
                expires_in_seconds=config.CONFIRMATION_TTL_SECONDS if confirmation_id else None,
                cart=view, checks=checks, delivery_address=address, next_step=next_step)

        void_confirmations(s, user)  # only the newest preview counts, so two ids can never place two orders
        failed = [c for c in checks if not c.passed]
        if any(c.severity == "hard" for c in failed):
            step = "Tell the user which check failed and fix the cart. Do not order."
            if all(c.rule in ("price_limit", "delivery_time") for c in failed if c.severity == "hard"):
                step += " Or, only if the user agrees to go over their limit, call preview_order again with the higher limit."
            return result("blocked", step)

        if approvals := [c for c in failed if c.severity == "approval"]:
            # Approval only counts for a cart we already showed, so it takes two calls.
            asked = _fingerprint(user, view, cart.rules, friends)
            if cart.approval_hash != asked or approved_total != view.total:
                cart.approval_hash = asked
                return result("needs_approval",
                              f"Ask the user to approve: {'; '.join(c.detail for c in approvals)}. Only after they "
                              f"agree, call preview_order again with approved_total={view.total}.")
            for check in approvals:
                check.passed, check.detail = True, check.detail + " (you approved this)"
                for name, rule, agreed in (("max_total", "price_limit", view.total),
                                           ("max_eta_minutes", "delivery_time", view.eta_minutes)):
                    if check.rule == rule:  # the contract moves to what the user agreed to, not to what the tool asked
                        cart.rules = cart.rules | {name: agreed}

        cart.rules = {k: v for k, v in cart.rules.items() if k != "asked_raise"}
        view.applied_rules = describe(rules_for(user, cart), cart.rules)
        confirmation_id = "cnf_" + secrets.token_urlsafe(18)
        s.add(Confirmation(id=confirmation_id, user_id=user.id, cart_hash=_fingerprint(user, view, cart.rules, friends),
                           expires_at=now() + timedelta(seconds=config.CONFIRMATION_TTL_SECONDS)))
        return result("ready", "Show this to the user and wait for a clear yes before place_order.",
                      confirmation_id)


def place_order(user, confirmation_id: str) -> schemas.OrderOut:
    again = "Call preview_order again and show the user the new summary."
    with Session.begin() as s:
        conf = s.get(Confirmation, confirmation_id or "")
        if conf is None or conf.user_id != user.id:
            raise Refusal("INVALID_CONFIRMATION", "That confirmation id is not valid.", again)
        if conf.used_at is not None:
            raise Refusal("CONFIRMATION_VOID", "That confirmation id was used, or the cart changed after it.", again)
        if conf.expires_at < now():
            raise Refusal("CONFIRMATION_EXPIRED", "That confirmation id has expired.", again)
        cart = load_cart(s, user, lock=True)
        friends = group.friends_in(s, user)
        view = _view(user, cart, friends)
        if not view.restaurant_id:
            raise Refusal("CART_CHANGED", "The cart is empty now.", again)
        if _fingerprint(user, view, cart.rules, friends) != conf.cart_hash:
            raise Refusal("CART_CHANGED", "The cart or profile changed after the preview.", again)
        if failed := [c for c in _checks(user, cart, view, friends) if not c.passed and c.severity == "hard"]:
            raise Refusal("CHECK_FAILED", "; ".join(c.detail for c in failed), again)

        # Single use even if two requests arrive together: only one update can match.
        claimed = s.execute(update(Confirmation).where(
            Confirmation.id == conf.id, Confirmation.used_at.is_(None)).values(used_at=now()))
        if claimed.rowcount != 1:
            raise Refusal("CONFIRMATION_VOID", "That confirmation id was already used.", again)

        cat = catalog()
        order = Order(
            id="ord_" + secrets.token_hex(5), user_id=user.id, restaurant_id=view.restaurant_id,
            lines=[line.model_dump() for line in view.lines + view.friends], total=view.total,
            address=delivery_address(user),
            prep_minutes=max(cat.dishes[line.dish_id].prep_minutes for line in view.lines + view.friends),
            eta_minutes=view.eta_minutes, placed_at=now())
        s.add(order)
        close_group(s, user, order.id if view.friends else None)  # an order without friends is not theirs to follow
        # The next order starts free of this one's limits, but an allergy is about the person: only the user clears it.
        cart.rules = {k: v for k, v in cart.rules.items() if k in HEALTH}
        cart.items, cart.restaurant_id, cart.approval_hash = {}, None, None
        return _order_out(order)


def status_of(order: Order, at=None) -> str:
    """The simulator. Status is worked out from the clock, so it survives restarts."""
    if order.cancelled_at:
        return "CANCELLED"
    minutes = ((at or now()) - order.placed_at).total_seconds() * config.SIM_SPEED / 60
    out_at = max(order.prep_minutes, 4)
    stages = [(max(order.eta_minutes, out_at + 1), "DELIVERED"), (out_at, "OUT_FOR_DELIVERY"),
              (3, "PREPARING"), (1, "ACCEPTED")]
    return next((name for start, name in stages if minutes >= start), "PLACED")


def _order_out(order: Order) -> schemas.OrderOut:
    return schemas.OrderOut(
        order_id=order.id, status=status_of(order),
        restaurant_name=catalog().restaurants[order.restaurant_id].name,
        lines=order.lines, total=order.total, eta_minutes=order.eta_minutes,
        delivery_address=order.address, placed_at=order.placed_at)


def _own_order(s, user, order_id: str | None) -> Order:
    if order_id:
        order = s.get(Order, order_id)
    else:
        order = s.scalars(select(Order).where(Order.user_id == user.id)
                          .order_by(Order.placed_at.desc()).limit(1)).first()
    if order is None or order.user_id != user.id:  # same answer for "missing" and "not yours"
        raise Refusal("ORDER_NOT_FOUND", "No such order on your account.")
    return order


def track_order(user, order_id: str | None = None) -> schemas.OrderOut:
    with Session() as s:
        return _order_out(_own_order(s, user, order_id))


def list_orders(user, limit: int = 20) -> list[schemas.OrderOut]:
    with Session() as s:
        rows = s.scalars(select(Order).where(Order.user_id == user.id)
                         .order_by(Order.placed_at.desc()).limit(limit))
        return [_order_out(o) for o in rows]


def cancel_order(user, order_id: str) -> schemas.OrderOut:
    with Session.begin() as s:
        order = _own_order(s, user, order_id)
        status = status_of(order)
        if status in ("OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"):
            raise Refusal("CANNOT_CANCEL", f"The order is already {status}.")
        order.cancelled_at = now()
        return _order_out(order)
