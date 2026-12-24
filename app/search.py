"""Search and menus. Unsafe dishes are filtered before anyone sees them."""
import functools
import re

from . import geo, schemas, wish
from .catalog import catalog
from .contract import describe, remember
from .guard import blocked_reasons, normalise_diet, stricter_diet

# Words that describe a craving, not a dish name. Assistants often put them in `query`.
_FILLER = set("""a an the some any food foods dish dishes meal lunch dinner breakfast snack something anything
    with and for from of in at order get want please me i my restaurant place light nice good best tasty
    whatever they recommend spicy hot mild sweet jain vegetarian vegan or under below within less than up upto max budget
    rs rupees inr free without no not non allergic allergy intolerant am is are to that this it make two three four five six ten
    people person persons min mins minute minutes hour hours arrive arrives deliver delivery delivered fast quick cheap
    safe options option have can you eat today tonight now recommend ka ki ke se hai chahiye mujhe kuch""".split())


def dish_out(dish, restaurant, user) -> schemas.DishOut:
    return schemas.DishOut(
        dish_id=dish.id, name=dish.name, price=dish.price, veg_type=dish.veg_type,
        spice_level=dish.spice_level, allergens=dish.allergens, rating=dish.rating,
        eta_minutes=dish.prep_minutes + geo.travel_minutes(restaurant, user),
    )


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower()) if w not in _FILLER}


@functools.cache
def _vocabulary() -> frozenset[str]:
    """Every word that appears in a dish name or cuisine."""
    names = [d.name for d in catalog().dishes.values()] + [r.cuisine for r in catalog().restaurants.values()]
    return frozenset(w for name in names for w in _words(name))


def _wanted(query: str, avoid: set[str]) -> tuple[list[set[str]], set[str]]:
    """The dish words of a query as alternatives ("paneer or veg biryani"), and the words we ignored."""
    parts = [_words(part) - avoid for part in re.split(r"\bor\b", query.lower())]
    known = [part & _vocabulary() for part in parts]
    if not any(known):  # nothing recognised: keep it, so "pizza" is an honest no
        return [part for part in parts if part], set()
    return [part for part in known if part], set().union(*parts) - set().union(*known)


def _matches(wanted: list[set[str]], dish, restaurant) -> bool:
    have = _words(f"{dish.name} {restaurant.cuisine}")
    return not wanted or any(words <= have for words in wanted)


def _named_restaurants(query: str, city: str):
    """Is the query naming a restaurant? Returns (exact matches, similar names, leftover words).

    Names look like "Dosa Junction 7". The number matters: "Spice House 7" must not
    quietly become "Spice House 64"."""
    tokens = re.findall(r"[a-z]+|\d+", query.lower())
    numbers = {t for t in tokens if t.isdigit()}
    exact, similar, used = [], [], set()
    for r in catalog().restaurants.values():
        *base, number = r.name.lower().split()
        if not set(base) <= set(tokens):
            continue
        used |= set(base)
        if r.city == city and (number in numbers or not numbers):
            exact.append(r)
        else:
            similar.append(r)
    left = " ".join(t for t in tokens if t not in used and not t.isdigit())
    return exact, similar, left


def search(user, *, query=None, cuisine=None, max_price=None, min_rating=None,
           max_eta_minutes=None, min_spice=None, max_spice=None, veg_only=False, diet=None,
           exclude_allergens=(), sort_by="rating", limit=5) -> schemas.SearchOut:
    # Assistants often paste the user's whole sentence as the query, so read it like a wish.
    # Diet and allergies found there join the contract; price and time only filter this search.
    read = wish.read((query or "")[:300])
    if diet and read.diet:
        diet = stricter_diet(normalise_diet(diet), read.diet)
    diet = diet or read.diet
    rules, said = remember(user, diet=diet, allergens=[*exclude_allergens, *read.allergens])
    if read.max_total:
        per_dish = read.max_total // (read.quantity or 1)
        max_price = min(max_price or per_dish, per_dish)
    max_eta_minutes = max_eta_minutes or read.max_eta_minutes
    unpinned = (max_price and "max_total" not in said) or (max_eta_minutes and "max_eta_minutes" not in said)
    contract = describe(rules, said)
    rules = rules.tighten("veg" if veg_only else None)  # for this search only
    # Limits already in the contract apply even if the assistant forgot to pass them.
    max_price = min((x for x in (max_price, said.get("max_total")) if x is not None), default=None)
    max_eta_minutes = min((x for x in (max_eta_minutes, said.get("max_eta_minutes")) if x is not None), default=None)

    cat = catalog()
    in_city = [r for r in cat.restaurants.values() if r.city == user.city]
    open_places = [r for r in in_city if geo.open_now(r, user)]
    notes: list[str] = []
    if rules.untracked:
        notes.append(f"The menu data does not track {', '.join(sorted(rules.untracked))}. "
                     "Tell the user you cannot verify that allergy.")

    if query:
        exact, similar, left = _named_restaurants(query, user.city)
        if exact:
            query, cuisine = left, None
            if closed := [r.name for r in exact if not geo.open_now(r, user)]:
                notes.append(f"{', '.join(closed)} is closed right now.")
            open_places = [r for r in exact if geo.open_now(r, user)]
        elif similar:
            nearby = ", ".join(r.name for r in similar if r.city == user.city)
            notes.append(f"There is no restaurant with that name in {user.city}. "
                         + (f"Similar names here: {nearby}. " if nearby else "")
                         + "Which place or dish would the user like instead?")
            return schemas.SearchOut(results=[], applied_rules=contract, notes=notes, nearest=[])
        if min_spice is None and max_spice is None and re.search(r"\bspicy\b", query):
            min_spice = 3
    words, ignored = _wanted(query or "", _words(" ".join(read.allergens)))
    if ignored:
        notes.append(f"No menu mentions {', '.join(sorted(ignored))}; searched without it.")
    if unpinned:
        notes.append("Price and time filters applied to this search only. If they are the user's limits for "
                     "the order, pass them to preview_order.")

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
                if skip != "query" and not _matches(words, d, r):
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
        if words and open_places:
            named = [d for r in open_places for d in cat.menus[r.id] if _matches(words, d, r)]
            unsafe = [d for d in named if blocked_reasons(d, rules)]
            if named and len(unsafe) == len(named):
                why = sorted({reason for d in unsafe for reason in blocked_reasons(d, rules)})
                notes.append(f"All {len(named)} dishes matching '{query}' are unsafe for you: {'; '.join(why)}.")
            elif not named:
                notes.append(f"No open restaurant in {user.city} has a match for '{query}' right now.")
        nearest = _nearest(pool, words or None, cuisine, max_price, max_eta_minutes, min_spice, max_spice)
    return schemas.SearchOut(results=hits, applied_rules=contract, notes=notes, nearest=nearest)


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
    rules, said = remember(user)
    dishes, blocked = [], []
    for d in cat.menus[r.id]:
        if reasons := blocked_reasons(d, rules):
            blocked.append(schemas.BlockedDish(dish_id=d.id, name=d.name, reason="; ".join(reasons)))
        else:
            dishes.append(dish_out(d, r, user))
    return schemas.MenuOut(
        restaurant_id=r.id, name=r.name, cuisine=r.cuisine,
        open_now=geo.open_now(r, user) and r.city == user.city,
        applied_rules=describe(rules, said), dishes=dishes, blocked=blocked,
    )
