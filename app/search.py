"""Search and menus. Unsafe dishes are filtered before anyone sees them."""
import functools
import re
from dataclasses import dataclass

from . import geo, schemas, wish
from .catalog import catalog
from .contract import clear_cart, describe, remember
from .guard import blocked_reasons, lookup_allergen, normalise_diet, stricter_diet
from .hindi import to_latin

# Words that describe a craving or make a sentence, not a dish. Assistants often put them in `query`.
_FILLER = set("""a an the some any food foods dish dishes meal lunch dinner breakfast snack something anything
    with and for from of in at order get want please me i my restaurant place light nice good best tasty
    whatever they recommend spicy hot mild sweet jain vegetarian vegan or under below within less than up upto max budget
    rs rupees inr free without no not non allergic allergy intolerant am is are to that this it make two three four five six ten
    people person persons min mins minute minutes hour hours arrive arrives deliver delivery delivered fast quick cheap
    safe options option have can you eat today tonight now ka ki ke se hai chahiye mujhe kuch find show give suggest looking
    look need would like love hungry what which who kid kids child wife husband friend mom dad surprise house home office
    teekha tikha meetha chatpata mein kam rupaye tak andar bhi de do ek teen char karo kar main khana sirf plate plates
    serve serves serving available near nearby around popular top rated highly rating go all kind type really very too just
    im ill id us we he she family party time soon again more another bit little lot send bring there here open but except
    craving feel feeling mood fresh only please thanks hello hi hey genie let lets see could should will be on by""".split())
_NOT_THIS = {"no", "not", "without", "except", "minus", "bina"}  # "no chicken"; "anything but paneer" is read in _unwanted

_MEATS = {"chicken", "mutton", "fish", "prawn", "prawns", "egg", "eggs"}  # "no chicken, mutton or egg"


def dish_out(dish, restaurant, user) -> schemas.DishOut:
    return schemas.DishOut(
        dish_id=dish.id, name=dish.name, price=dish.price, veg_type=dish.veg_type,
        spice_level=dish.spice_level, allergens=dish.allergens, rating=dish.rating,
        eta_minutes=dish.prep_minutes + geo.travel_minutes(restaurant, user),
    )


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower()) if w not in _FILLER and len(w.rstrip("s")) > 1}


@functools.cache
def _vocabulary() -> frozenset[str]:
    """Every word that appears in a dish name or cuisine."""
    names = [d.name for d in catalog().dishes.values()] + [r.cuisine for r in catalog().restaurants.values()]
    return frozenset(w for name in names for w in _words(name))


@dataclass
class _Part:
    """One thing the user asked for: all these words, and maybe veg or non-veg."""
    words: set[str]
    kind: str | None = None

    def fits(self, dish, have: set[str]) -> bool:
        return self.words <= have and (self.kind is None or (dish.veg_type == "veg") == (self.kind == "veg"))


def _part(text: str) -> _Part:
    kind = None
    if re.search(r"\bnon[\s-]?veg", text):
        kind, text = "nonveg", re.sub(r"\bnon[\s-]?veg\w*", " ", text)
    elif re.search(r"\bveg\b", text):
        kind, text = "veg", re.sub(r"\bveg\b", " ", text)
    return _Part(_words(text), kind)


def _one_dish(words: list[str]) -> bool:
    return any({w.rstrip("s") for w in words} <= _have(d) for d in catalog().dishes)


def _unwanted(query: str) -> tuple[list[set[str]], str]:
    """Pull "no chicken" and "without paneer" out of a query: (names to skip, the rest).
    They filter this search only; a taste is not an allergy, so nothing is pinned."""
    query = wish._NO_FLESH.sub(" ", query)  # "non veg nahi" is a diet (wish.py), not a request for non-veg
    query = re.sub(r"\b(?:don'?t|do not|never) (?:want|like|eat|need|send|give(?: me)?)\b", "no", query)
    query = re.sub(r"\b(anything|everything|all) but\b", r"\1 except", query)
    skip, kept, tokens, i = [], [], re.findall(r"[a-z]+|[^a-z\s]", query), 0

    def known(at, words=tokens):
        return at < len(words) and words[at] != "veg" and words[at].rstrip("s") in _vocabulary()
    while i < len(tokens):
        at = i + 1
        if tokens[i] in _NOT_THIS:
            while at < len(tokens) and tokens[at] in ("any", "the", "more", "even"):
                at += 1
        if tokens[i] in _NOT_THIS and known(at):
            while True:
                end = at
                while known(end):
                    end += 1
                if not _one_dish(tokens[at:end]):  # "no peanut bhel puri" wants the bhel puri
                    end = at + 1
                skip.append({w.rstrip("s") for w in tokens[at:end]})
                at = end
                listed = tokens[at:at + 1] == [","] and set(tokens[at + 1:at + 2]) <= _MEATS and tokens[at + 2:at + 3] in (["or"], ["nor"])
                if not (at < len(tokens) and (tokens[at] in ("or", "nor") or listed) and known(at + 1)):
                    break
                at += 1
            i = at
        elif tokens[i] in ("nahi", "nahin", "mat") and kept and known(len(kept) - 1, kept):
            start = len(kept) - 1
            while start and known(start - 1, kept) and _one_dish(kept[start - 1:]):  # "egg biryani nahi" is one dish
                start -= 1
            skip.append({w.rstrip("s") for w in kept[start:]})
            del kept[start:]
            i += 1
        else:
            kept.append(tokens[i])
            i += 1
    return skip, " ".join(kept)


def _wanted(query: str, avoid: set[str], split: str = r"\bor\b") -> tuple[list[_Part], set[str]]:
    """What a query asks for, as alternatives ("paneer or veg biryani"), and the words we ignored."""
    parts = [_part(text) for text in re.split(split, query)]
    ignored = set()
    if any(p.words & _vocabulary() for p in parts):  # nothing recognised: keep it, so "pizza" is an honest no
        ignored = set().union(*(p.words - _vocabulary() for p in parts)) - avoid
        for p in parts:
            p.words &= _vocabulary()
    for p in parts:
        p.words -= avoid
    return [p for p in parts if p.words or p.kind], ignored


@functools.lru_cache(maxsize=4096)
def _have(dish_id: str) -> frozenset[str]:
    dish = catalog().dishes[dish_id]
    return frozenset(_words(f"{dish.name} {catalog().restaurants[dish.restaurant_id].cuisine}"))


def _named_restaurants(query: str, city: str):
    """Is the query naming a restaurant? Returns (exact matches, similar names, the rest of the query).

    Names look like "Dosa Junction 7". The number matters: "Spice House 7" must not quietly become
    "Spice House 64". The words must stand together: "a dosa to my house" names no restaurant."""
    exact, similar, spans = [], [], []
    for r in catalog().restaurants.values():
        *base, number = r.name.lower().split()
        found = re.search(r"\b" + r"\s+".join(base) + r"\b(?:\s*#?\s*(\d+)\b(?!\s*(?:rs|rupee|min|plate|₹)))?", query)
        if not found:
            continue
        spans.append(found.group())
        (exact if r.city == city and found[1] in (number, None) else similar).append(r)
    left = query
    for span in sorted(set(spans), key=len, reverse=True):
        left = left.replace(span, " ")
    return exact, similar, left


def search(user, *, query=None, cuisine=None, max_price=None, min_rating=None,
           max_eta_minutes=None, min_spice=None, max_spice=None, veg_only=False, diet=None,
           exclude_allergens=(), sort_by="rating", limit=5, start_new_order=False) -> schemas.SearchOut:
    if start_new_order:  # first, so that what is said in this very search belongs to the new order
        clear_cart(user, keep_allergies=True)
    # Assistants often paste the user's whole sentence as the query, so read it like a wish.
    # Diet and allergies found there join the contract; price and time only filter this search.
    query = to_latin((query or "")[:300].lower())
    read = wish.read(query)
    if diet and read.diet:
        diet = stricter_diet(normalise_diet(diet), read.diet)
    diet = diet or read.diet
    rules, said = remember(user, diet=diet, allergens=[*exclude_allergens, *read.allergens])
    if read.max_total:
        per_dish = read.max_total // (read.quantity or 1)
        max_price = min(max_price or per_dish, per_dish)
    max_eta_minutes = max_eta_minutes or read.max_eta_minutes
    unpinned = (max_price and "max_total" not in said) or (max_eta_minutes and "max_eta_minutes" not in said)
    if min_spice is None and max_spice is None:
        min_spice, max_spice = read.min_spice, read.max_spice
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

    place = None
    if query:
        exact, similar, left = _named_restaurants(query, user.city)
        if exact:
            query, cuisine, place = left, None, " or ".join(r.name for r in exact[:3])
            notes += [f"{r.name} is closed right now" + (f" and opens at {geo.opening_time(r)}." if r.is_open else ", until further notice.")
                      for r in exact if not geo.open_now(r, user)]
            open_places = [r for r in exact if geo.open_now(r, user)]
        elif similar:
            nearby = ", ".join(r.name for r in similar if r.city == user.city)
            called = " ".join(re.search(r"\b" + r"\s+".join(similar[0].name.lower().split()[:-1]) + r"\b(?:\s*#?\s*\d+)?", query)[0].split()).title()
            notes.append(f"There is no restaurant called {called} in {user.city}. "
                         + (f"Similar names here: {nearby}. " if nearby else "")
                         + "Which place or dish would the user like instead?")
            return schemas.SearchOut(city=user.city, results=[], applied_rules=contract, notes=notes, nearest=[])
    skip, rest = _unwanted(query)
    avoid = _words(" ".join(read.allergens))
    parts, ignored = _wanted(rest, avoid)

    def matches(d) -> bool:
        have = _have(d.id)
        return (not parts or any(p.fits(d, have) for p in parts)) and not any(run <= have for run in skip)

    def sold() -> bool:
        return any(matches(d) for r in open_places for d in cat.menus[r.id])
    if parts and not sold():  # "butter chicken with jeera rice" is two dishes
        several, more = _wanted(rest, avoid, r"\b(?:or|and|with|plus|aur)\b|[,&+]")
        if len(several) > 1:
            whole, parts = parts, several
            if sold():
                ignored |= more
                notes.append("No single dish has all of that, so each part is shown.")
            else:
                parts = whole
    if allergen_words := sorted(w for w in ignored if lookup_allergen(w)):
        notes.append(f"'{', '.join(allergen_words)}' was NOT excluded. If the user must avoid it, pass exclude_allergens.")
    if ignored := sorted(w for w in ignored if not lookup_allergen(w)):
        notes.append(f"No menu mentions {', '.join(ignored)}; searched without it.")
    if re.search(r"[^\W\d_a-z]", query):
        notes.append("Part of the request was not understood. Send dish names in English letters.")
        if not (parts or read.clauses() or cuisine or read.min_spice or read.max_spice):
            return schemas.SearchOut(city=user.city, results=[], applied_rules=contract, notes=notes, nearest=[])
    if unpinned:
        notes.append("Price and time filters applied to this search only. If they are the user's limits for "
                     "the order, pass them to preview_order.")

    if cuisine and not any(r.cuisine.lower() == cuisine.lower() for r in open_places):
        available = ", ".join(sorted({r.cuisine for r in open_places}))
        notes.append(f"No open {cuisine} restaurant in {user.city} right now. Available: {available}.")

    def pool(relax: str | None = None):
        """Safe dishes passing every filter except the one named in `relax`."""
        for r in open_places:
            if cuisine and relax != "cuisine" and r.cuisine.lower() != cuisine.lower():
                continue
            if min_rating and r.rating < min_rating:
                continue
            travel = geo.travel_minutes(r, user)
            for d in cat.menus[r.id]:
                if blocked_reasons(d, rules):
                    continue
                if relax != "query" and not matches(d):
                    continue
                if max_price is not None and relax != "max_price" and d.price > max_price:
                    continue
                if (max_eta_minutes is not None and relax != "max_eta_minutes"
                        and d.prep_minutes + travel > max_eta_minutes):
                    continue
                if min_spice is not None and relax != "min_spice" and d.spice_level < min_spice:
                    continue
                if max_spice is not None and relax != "max_spice" and d.spice_level > max_spice:
                    continue
                yield r, d, d.prep_minutes + travel

    # A taste from the profile only decides what comes first, and never against "cheapest" or "fastest".
    likes = wish.read(user.taste or "") if min_spice is None and max_spice is None else wish.Wish()

    def off_taste(d) -> bool:
        return d.spice_level > (likes.max_spice or 5) or d.spice_level < (likes.min_spice or 0)
    order = {
        "rating": lambda x: (-x[1].rating, x[1].price, x[2]),
        "price": lambda x: (x[1].price, -x[1].rating, x[2]),
        "eta": lambda x: (x[2], -x[1].rating, x[1].price),
    }.get(sort_by) or (lambda x: (-x[1].rating, x[1].price, x[2]))

    # Menus repeat a name at several prices; show each name once, best first.
    grouped: dict[str, dict[str, tuple]] = {}
    for r, d, eta in sorted(pool(), key=lambda x: (*order(x), off_taste(x[1])) if sort_by in ("price", "eta") else (off_taste(x[1]), *order(x))):
        grouped.setdefault(r.id, {}).setdefault(d.name, (r, d, eta))

    def covered(names) -> list[tuple]:
        """The best dish for each part of the wish, then the rest."""
        found = list(names.values())
        first = [next((x for x in found if p.fits(x[1], _have(x[1].id))), None) for p in parts]
        first = list({x[1].id: x for x in first if x}.values())
        return first + [x for x in found if x not in first]
    places = sorted(grouped.items(), key=lambda item: -sum(
        any(p.fits(d, _have(d.id)) for _, d, _ in item[1].values()) for p in parts))

    hits = [
        schemas.RestaurantHit(
            restaurant_id=rid, name=cat.restaurants[rid].name, cuisine=cat.restaurants[rid].cuisine,
            rating=cat.restaurants[rid].rating, open_now=True,
            dishes=[dish_out(d, r, user) for r, d, _ in covered(names)[:4]],
        )
        for rid, names in places[:max(1, min(limit, 10))]
    ]

    def note_if_all_unsafe(dishes: list, what: str):
        if dishes and all(blocked_reasons(d, rules) for d in dishes):
            why = sorted({reason for d in dishes for reason in blocked_reasons(d, rules)})
            notes.append(f"All {len(dishes)} {what} are unsafe for you: {'; '.join(why)}.")

    on_menus = [d for r in open_places for d in cat.menus[r.id]]
    if len(parts) > 1:  # two dishes: each gets its own reason, also when the other one was found
        for p in parts:
            name = " ".join(dict.fromkeys(w for w in re.findall(r"[a-z]+", rest.lower()) if _words(w) & p.words))
            note_if_all_unsafe([d for d in on_menus if matches(d) and p.fits(d, _have(d.id))], f"dishes here matching '{name}'" if name else f"{p.kind} dishes here")
    nearest: list[schemas.Relaxation] = []
    if not hits:
        asked = " ".join(w for w in query.split() if not _words(w) & set(ignored)) or "that"
        if (parts or skip) and not (place and not open_places):  # a closed place was reported above
            named = [d for d in on_menus if matches(d)]
            if len(parts) < 2:
                note_if_all_unsafe(named, f"dishes here matching '{asked}'")
            if not named:
                later = [r for r in in_city if r not in open_places and any(matches(d) for d in cat.menus[r.id])]
                soon = [r for r in later if r.is_open and any(matches(d) and not blocked_reasons(d, rules) for d in cat.menus[r.id])]
                soon.sort(key=lambda r: geo.minutes_until_open(r, user))
                opening = f"; {soon[0].name} opens at {geo.opening_time(soon[0])}" if soon else ""
                notes.append(f"{place} has no match for '{asked}'." if place else
                             f"No open restaurant in {user.city} has a match for '{asked}' right now{opening}." if later else
                             f"No restaurant in {user.city} has a match for '{asked}' on its menu, open or closed.")
        elif cuisine:
            note_if_all_unsafe([d for r in open_places if r.cuisine.lower() == cuisine.lower() for d in cat.menus[r.id]], f"{cuisine} dishes here")
        elif place:
            note_if_all_unsafe(on_menus, f"dishes at {place}")
        if not open_places and not place:
            first = min((r for r in in_city if r.is_open), key=lambda r: geo.minutes_until_open(r, user))
            notes.append(f"Every restaurant in {user.city} is closed at this hour. The first one, {first.name}, opens at {geo.opening_time(first)}.")
        if any(k in said for k in ("diet", "max_total", "max_eta_minutes")):
            notes.append("Limits said earlier for this order still apply. If the user has moved on to a different order, "
                         "search again with start_new_order=true.")
        nearest = _nearest(pool, parts or None, cuisine, max_price, max_eta_minutes, min_spice, max_spice)
    return schemas.SearchOut(city=user.city, results=hits, applied_rules=contract, notes=notes, nearest=nearest)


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
        found = sorted(pool(relax=name), key=key)
        if found:
            r, d, eta = found[0]
            out.append(schemas.Relaxation(
                change=describe(d, eta), matches=len(found),
                example=f"{d.name} ({d.id}) from {r.name}, Rs {d.price}, {eta} min",
            ))
    return out


def menu(user, restaurant_id: str) -> schemas.MenuOut | None:
    cat = catalog()
    named = restaurant_id.strip().lower()  # models often pass "Dosa Junction 7" where the id belongs
    r = cat.restaurants.get(restaurant_id) or next((r for r in cat.restaurants.values() if r.city == user.city and r.name.lower() == named), None)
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
        restaurant_id=r.id, name=r.name, city=r.city, cuisine=r.cuisine,
        open_now=geo.open_now(r, user) and r.city == user.city,
        applied_rules=describe(rules, said), dishes=dishes, blocked=blocked,
    )
