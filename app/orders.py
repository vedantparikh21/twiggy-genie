"""Cart, preview, place, track and cancel. The rules that protect money and
health are enforced here, whatever the model or client says."""
import hashlib
import json
import secrets
from datetime import timedelta

from sqlalchemy import select, update

from . import config, geo, schemas
from .catalog import catalog
from .db import Cart, Confirmation, Order, Session, now
from .guard import Rules, allergen_violations, blocked_reasons, diet_violation, stricter_diet
from .search import applied, profile_rules


class Refusal(Exception):
    """A request we turn down, with a code a program can read and a hint a model can follow."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def __str__(self) -> str:
        return f"{self.code}: {self.message} {self.hint}".strip()


def _cart(s, user) -> Cart:
    cart = s.get(Cart, user.id)
    if cart is None:
        cart = Cart(user_id=user.id, items={}, rules={})
        s.add(cart)
    return cart


def _rules(user, cart: Cart) -> Rules:
    return profile_rules(user).tighten(cart.rules.get("diet"), cart.rules.get("allergens", []))


def _remember(user, cart: Cart, diet=None, exclude_allergens=(), max_total=None, max_eta_minutes=None):
    """Keep what the user asked for. Safety rules only get stricter until the order is placed."""
    rules = _rules(user, cart).tighten(diet, exclude_allergens)
    remembered = dict(cart.rules)
    remembered["diet"] = stricter_diet(rules.diet, remembered.get("diet"))
    remembered["allergens"] = sorted(rules.allergens)
    if max_total is not None:
        remembered["max_total"] = max_total
    if max_eta_minutes is not None:
        remembered["max_eta_minutes"] = max_eta_minutes
    cart.rules = remembered


def _view(user, cart: Cart) -> schemas.CartOut:
    cat = catalog()
    lines, preps = [], []
    for dish_id, qty in cart.items.items():
        d = cat.dishes[dish_id]
        preps.append(d.prep_minutes)
        lines.append(schemas.CartLine(
            dish_id=d.id, name=d.name, quantity=qty, unit_price=d.price, line_total=d.price * qty,
            spice_level=d.spice_level, allergens=d.allergens))
    r = cat.restaurants.get(cart.restaurant_id) if lines else None
    return schemas.CartOut(
        restaurant_id=r.id if r else None, restaurant_name=r.name if r else None,
        lines=lines, total=sum(line.line_total for line in lines),
        eta_minutes=max(preps) + geo.travel_minutes(r, user) if r else None,
        applied_rules=applied(_rules(user, cart)))


def view_cart(user) -> schemas.CartOut:
    with Session.begin() as s:
        return _view(user, _cart(s, user))


def add_to_cart(user, dish_id: str, quantity: int = 1, mode: str = "add",
                replace_cart: bool = False, diet=None, exclude_allergens=()) -> schemas.CartOut:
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

    with Session.begin() as s:
        cart = _cart(s, user)
        _remember(user, cart, diet, exclude_allergens)
        items = dict(cart.items)

        if quantity == 0:  # removing is always allowed
            items.pop(dish_id, None)
        else:
            if restaurant.city != user.city:
                raise Refusal("NOT_DELIVERABLE", f"{restaurant.name} is in {restaurant.city}, not {user.city}.")
            if not geo.open_now(restaurant, user):
                raise Refusal("RESTAURANT_CLOSED", f"{restaurant.name} is closed.", "Pick another restaurant.")
            if reasons := blocked_reasons(dish, _rules(user, cart)):
                raise Refusal("BLOCKED_BY_SAFETY_RULE", f"{dish.name} {'; '.join(reasons)}.",
                              "Do not retry this dish. Offer a safe alternative.")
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

        cart.items = items
        return _view(user, cart)


def _fingerprint(user, view: schemas.CartOut, rules: dict) -> str:
    """Anything that changes what the user agreed to changes this hash."""
    payload = [user.id, view.restaurant_id, [(x.dish_id, x.quantity, x.unit_price) for x in view.lines],
               view.total, user.address, user.lat, user.lng, rules, user.diet, sorted(user.allergens), user.budget]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _checks(user, cart: Cart, view: schemas.CartOut) -> list[schemas.Check]:
    cat, rules = catalog(), _rules(user, cart)
    dishes = [cat.dishes[line.dish_id] for line in view.lines]
    restaurant = cat.restaurants[view.restaurant_id]

    bad_diet = [d.name for d in dishes if diet_violation(d, rules.diet)]
    bad_allergen = [d.name for d in dishes if allergen_violations(d, rules.allergens)]
    checks = [
        schemas.Check(rule="open", passed=geo.open_now(restaurant, user) and restaurant.city == user.city,
                      detail=f"{restaurant.name} must be open and deliver in {user.city}"),
        schemas.Check(rule="diet", passed=not bad_diet,
                      detail=f"not {rules.diet}: {', '.join(bad_diet)}" if bad_diet else f"every dish is {rules.diet}-safe"),
        schemas.Check(rule="allergens", passed=not bad_allergen,
                      detail=(f"unsafe: {', '.join(bad_allergen)}" if bad_allergen else
                              f"free of {', '.join(sorted(rules.allergens))}" if rules.allergens else "no allergies listed")),
    ]
    if (limit := cart.rules.get("max_total")) is not None:
        checks.append(schemas.Check(rule="price_limit", passed=view.total <= limit,
                                    detail=f"Rs {view.total} against your limit of Rs {limit}"))
    if (limit := cart.rules.get("max_eta_minutes")) is not None:
        checks.append(schemas.Check(rule="delivery_time", passed=view.eta_minutes <= limit,
                                    detail=f"{view.eta_minutes} min against your limit of {limit} min"))
    return checks


def _approvals(user, total: int) -> list[schemas.Check]:
    """Money rules that need the user's explicit yes rather than a flat no.
    A limit passed by a model can add a check but never remove these."""
    out = []
    if total > user.budget:
        out.append(schemas.Check(rule="default_budget", passed=False,
                                 detail=f"Rs {total} is above your usual budget of Rs {user.budget}"))
    if total > config.LARGE_ORDER_LIMIT:
        out.append(schemas.Check(rule="large_order", passed=False,
                                 detail=f"Rs {total} is above Rs {config.LARGE_ORDER_LIMIT}"))
    return out


def preview_order(user, max_total=None, max_eta_minutes=None, diet=None,
                  exclude_allergens=(), approved_total=None) -> schemas.PreviewOut:
    with Session.begin() as s:
        cart = _cart(s, user)
        if not cart.items:
            raise Refusal("EMPTY_CART", "The cart is empty.", "Add a dish first.")
        _remember(user, cart, diet, exclude_allergens, max_total, max_eta_minutes)
        view = _view(user, cart)
        checks = _checks(user, cart, view)
        approvals = _approvals(user, view.total)
        fingerprint = _fingerprint(user, view, cart.rules)
        address = user.address or f"{user.city} city centre (default)"

        def result(status, next_step, confirmation_id=None):
            return schemas.PreviewOut(
                status=status, confirmation_id=confirmation_id,
                expires_in_seconds=config.CONFIRMATION_TTL_SECONDS if confirmation_id else None,
                cart=view, checks=checks + approvals, delivery_address=address, next_step=next_step)

        if not all(c.passed for c in checks):
            return result("blocked", "Tell the user which check failed and fix the cart. Do not order.")

        if approvals:
            # Approval only counts for a cart we already showed, so it takes two calls.
            if cart.approval_hash != fingerprint or approved_total != view.total:
                cart.approval_hash = fingerprint
                return result("needs_approval",
                              f"Ask the user to approve Rs {view.total}. Only after they agree, call "
                              f"preview_order again with approved_total={view.total}.")
            for check in approvals:
                check.passed, check.detail = True, check.detail + " (approved by user)"

        # Only the newest preview can be ordered, so two ids can never place two orders.
        s.execute(update(Confirmation).where(
            Confirmation.user_id == user.id, Confirmation.used_at.is_(None)).values(used_at=now()))
        confirmation_id = "cnf_" + secrets.token_urlsafe(18)
        s.add(Confirmation(id=confirmation_id, user_id=user.id, cart_hash=fingerprint,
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
            raise Refusal("CONFIRMATION_USED", "That confirmation id was already used.", again)
        if conf.expires_at < now():
            raise Refusal("CONFIRMATION_EXPIRED", "That confirmation id has expired.", again)
        cart = _cart(s, user)
        if not cart.items:
            raise Refusal("CART_CHANGED", "The cart is empty now.", again)
        view = _view(user, cart)
        if _fingerprint(user, view, cart.rules) != conf.cart_hash:
            raise Refusal("CART_CHANGED", "The cart or profile changed after the preview.", again)
        if failed := [c for c in _checks(user, cart, view) if not c.passed]:
            raise Refusal("CHECK_FAILED", "; ".join(c.detail for c in failed), again)

        # Single use even if two requests arrive together: only one update can match.
        claimed = s.execute(update(Confirmation).where(
            Confirmation.id == conf.id, Confirmation.used_at.is_(None)).values(used_at=now()))
        if claimed.rowcount != 1:
            raise Refusal("CONFIRMATION_USED", "That confirmation id was already used.", again)

        cat = catalog()
        order = Order(
            id="ord_" + secrets.token_hex(5), user_id=user.id, restaurant_id=view.restaurant_id,
            lines=[line.model_dump() for line in view.lines], total=view.total,
            address=user.address or f"{user.city} city centre (default)",
            prep_minutes=max(cat.dishes[line.dish_id].prep_minutes for line in view.lines),
            eta_minutes=view.eta_minutes, placed_at=now())
        s.add(order)
        cart.items, cart.rules, cart.restaurant_id, cart.approval_hash = {}, {}, None, None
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
