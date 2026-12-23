"""Search and menus. Unsafe dishes are filtered before anyone sees them."""
import re

from . import geo, schemas
from .catalog import catalog
from .guard import Rules, blocked_reasons

_FILLER = {"a", "an", "the", "some", "food", "dish", "with", "and", "for"}


def profile_rules(user) -> Rules:
    return Rules(user.diet, frozenset(user.allergens))


def applied(rules: Rules) -> schemas.AppliedRules:
    return schemas.AppliedRules(diet=rules.diet, excluded_allergens=sorted(rules.allergens))


def dish_out(dish, restaurant, user) -> schemas.DishOut:
    return schemas.DishOut(
        dish_id=dish.id, name=dish.name, price=dish.price, veg_type=dish.veg_type,
        spice_level=dish.spice_level, allergens=dish.allergens, rating=dish.rating,
        eta_minutes=dish.prep_minutes + geo.travel_minutes(restaurant, user),
    )


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower()) if w not in _FILLER}


def _matches(query: str | None, dish, restaurant) -> bool:
    return not query or _words(query) <= _words(f"{dish.name} {restaurant.cuisine}")


def search(user, *, query=None, cuisine=None, max_price=None, min_rating=None,
           max_eta_minutes=None, min_spice=None, max_spice=None, veg_only=False,
           exclude_allergens=(), sort_by="rating", limit=5) -> schemas.SearchOut:
    rules = profile_rules(user).tighten("veg" if veg_only else None, exclude_allergens)
    cat = catalog()
    in_city = [r for r in cat.restaurants.values() if r.city == user.city]
    open_places = [r for r in in_city if geo.open_now(r, user)]
    notes: list[str] = []

    if cuisine and not any(r.cuisine.lower() == cuisine.lower() for r in open_places):
        available = ", ".join(sorted({r.cuisine for r in open_places}))
        notes.append(f"No open {cuisine} restaurant in {user.city} right now. Available: {available}.")

    def pool(skip: str | None = None):
        """Safe dishes passing every filter except the one named in `skip`."""
        for r in open_places:
            if cuisine and skip != "cuisine" and r.cuisine.lower() != cuisine.lower():
                continue
            if min_rating and r.rating < min_rating:
                continue
            travel = geo.travel_minutes(r, user)
            for d in cat.menus[r.id]:
                if blocked_reasons(d, rules):
                    continue
                if skip != "query" and not _matches(query, d, r):
                    continue
                if max_price is not None and skip != "max_price" and d.price > max_price:
                    continue
                if (max_eta_minutes is not None and skip != "max_eta_minutes"
                        and d.prep_minutes + travel > max_eta_minutes):
                    continue
                if min_spice is not None and skip != "min_spice" and d.spice_level < min_spice:
                    continue
                if max_spice is not None and skip != "max_spice" and d.spice_level > max_spice:
                    continue
                yield r, d, d.prep_minutes + travel

    order = {
        "rating": lambda x: (-x[1].rating, x[1].price, x[2]),
        "price": lambda x: (x[1].price, -x[1].rating, x[2]),
        "eta": lambda x: (x[2], -x[1].rating, x[1].price),
    }.get(sort_by) or (lambda x: (-x[1].rating, x[1].price, x[2]))

    # Menus repeat a name at several prices; show each name once, best first.
    grouped: dict[str, dict[str, tuple]] = {}
    for r, d, eta in sorted(pool(), key=order):
        grouped.setdefault(r.id, {}).setdefault(d.name, (r, d, eta))

    hits = [
        schemas.RestaurantHit(
            restaurant_id=rid, name=cat.restaurants[rid].name, cuisine=cat.restaurants[rid].cuisine,
            rating=cat.restaurants[rid].rating, open_now=True,
            dishes=[dish_out(d, r, user) for r, d, _ in list(names.values())[:4]],
        )
        for rid, names in list(grouped.items())[:max(1, min(limit, 10))]
    ]

    nearest: list[schemas.Relaxation] = []
    if not hits:
        if query:
            named = [d for r in open_places for d in cat.menus[r.id] if _matches(query, d, r)]
            unsafe = [d for d in named if blocked_reasons(d, rules)]
            if named and len(unsafe) == len(named):
                why = sorted({reason for d in unsafe for reason in blocked_reasons(d, rules)})
                notes.append(f"All {len(named)} dishes matching '{query}' are unsafe for you: {'; '.join(why)}.")
            elif not named:
                notes.append(f"No open restaurant in {user.city} serves '{query}' right now.")
        nearest = _nearest(pool, query, cuisine, max_price, max_eta_minutes, min_spice, max_spice)
    return schemas.SearchOut(results=hits, applied_rules=applied(rules), notes=notes, nearest=nearest)


def _nearest(pool, query, cuisine, max_price, max_eta, min_spice, max_spice):
    """'Nearest wish': relax one soft limit at a time. Diet and allergens are never relaxed."""
    out = []
    options = [
        ("max_eta_minutes", max_eta, lambda x: x[2], lambda d, eta: f"allow {eta} minutes"),
        ("max_price", max_price, lambda x: x[1].price, lambda d, eta: f"raise the price limit to Rs {d.price}"),
        ("min_spice", min_spice, lambda x: -x[1].spice_level, lambda d, eta: f"accept spice level {d.spice_level}"),
        ("max_spice", max_spice, lambda x: x[1].spice_level, lambda d, eta: f"accept spice level {d.spice_level}"),
        ("cuisine", cuisine, lambda x: -x[1].rating, lambda d, eta: "try another cuisine"),
        ("query", query, lambda x: -x[1].rating, lambda d, eta: "try a different dish"),
    ]
    for name, value, key, describe in options:
        if value is None:
            continue
        found = sorted(pool(skip=name), key=key)
        if found:
            r, d, eta = found[0]
            out.append(schemas.Relaxation(
                change=describe(d, eta), matches=len(found),
                example=f"{d.name} ({d.id}) from {r.name}, Rs {d.price}, {eta} min",
            ))
    return out


def menu(user, restaurant_id: str) -> schemas.MenuOut | None:
    cat = catalog()
    r = cat.restaurants.get(restaurant_id)
    if r is None:
        return None
    rules = profile_rules(user)
    dishes, blocked = [], []
    for d in cat.menus[r.id]:
        if reasons := blocked_reasons(d, rules):
            blocked.append(schemas.BlockedDish(dish_id=d.id, name=d.name, reason="; ".join(reasons)))
        else:
            dishes.append(dish_out(d, r, user))
    return schemas.MenuOut(
        restaurant_id=r.id, name=r.name, cuisine=r.cuisine,
        open_now=geo.open_now(r, user) and r.city == user.city,
        applied_rules=applied(rules), dishes=dishes, blocked=blocked,
    )
