"""What can I get? Code answers this from the menus, so Genie can never offer food that nobody sells.

It only shows dishes, it changes nothing. So a message read too widely costs a list, never a wrong order."""
import re

from . import basic, geo, night, search, wish
from .catalog import catalog
from .contract import remember
from .guard import blocked_reasons
from .hindi import to_latin

# No menu in the dataset has a drink.
_DRINK = re.compile(r"\b(?:drinks?|beverages?|juices?|lassi|chai|tea|coffee|sharbat|sharbath?|sherbet|(?:milk)?shakes?|smoothies?|sodas?|cola|coke|pepsi"
                    r"|lemonade|nimbu|neembu|buttermilk|chaas|thandai|beer|wine|water|paani(?! ?puri)|pani(?! ?puri)|peen[aei]|pine ka|pine ko)\b")
_ASKS = re.compile(
    r"\b(?:what|which|any|other|more|show|see|list|tell|kya|koi|kuch|kuchh|aur|kaun\w*|bata\w*|dikha\w*|batlao)\b[^.!?]{0,45}\b(?:options?|choices?|menu|available|milega|milta|milti|ideas?|preference)\b"
    r"|\b(?:options?|ideas?|menu|preference) (?:de|do|bata\w*|dikha\w*|kya)\b|\bkya[ -]kya\b"
    r"|\bwhat (?:all )?(?:do|can|should) (?:you|i|we) (?:have|get|eat|order|serve|sell|offer|try)\b|\bwhat(?:'s| is| else is) (?:there|open|on the menu)\b"
    r"|\boptions\b|\bshow me what\b|\bwhat else\b")
_SUGGEST = re.compile(r"\b(?:suggest\w*|recommend\w*)\b")
_OTHER = re.compile(r"\b(?:other|more|else|another|aur|doosr\w+|dusr\w+)\b")
# These ask for something else, whatever other words are there.
_NOT_MINE = re.compile(r"\b(?:cancel\w*|track\w*|status|remove|delete|hata\w*|refund|cart|swap|replace|change|badal\w*|allerg\w*|address|city|why|kyon|kyun?|remind\w*|ping|notify|pay\w*)\b")

_SAYS = {
    "English": {"drink": "No kitchen in {city} sells drinks, sorry! These are sweet or light instead. Tap one, or tell me what you like.",
                "only": "Here is what I found for {what}. Tap one, or tell me which.",
                "more": "Here are some more ideas from open kitchens in {city}. Tap one, or tell me what you like.",
                "all": "Here is what you can get in {city} right now. Tap one, or tell me what you like."},
    "Hinglish": {"drink": "Sorry, {city} ki kisi kitchen mein drinks nahi milte! Inki jagah kuch meetha ya halka dekhiye. Tap kijiye, ya bataiye kya pasand hai.",
                 "only": "{what} ke liye ye options hain. Tap kijiye, ya bataiye kaunsa chahiye.",
                 "more": "{city} ki khuli kitchens se kuch aur options. Tap kijiye, ya bataiye kya pasand hai.",
                 "all": "{city} mein abhi ye sab mil sakta hai. Tap kijiye, ya bataiye kya pasand hai."},
    "Hindi": {"drink": "माफ़ कीजिए, {city} की किसी रसोई में ड्रिंक्स नहीं मिलते! इनकी जगह कुछ मीठा या हल्का देखिए। टैप कीजिए, या बताइए क्या पसंद है।",
              "only": "{what} के लिए ये ऑप्शन हैं। टैप कीजिए, या बताइए कौन सा चाहिए।",
              "more": "{city} की खुली रसोइयों से कुछ और ऑप्शन। टैप कीजिए, या बताइए क्या पसंद है।",
              "all": "{city} में अभी ये सब मिल सकता है। टैप कीजिए, या बताइए क्या पसंद है।"},
}


def _plain(text: str) -> str:
    return to_latin(text.lower().replace("’", "'"))


def _base(name: str) -> str:
    return name.split(" (")[0]


def _cards(user, dishes: list, groups: int, each: int, skip: str = "") -> list[dict]:
    """The best few dishes per cuisine. The same dish at another place or in another size is no new idea."""
    menus, seen, late = catalog().restaurants, set(), []
    out: dict[str, list] = {}
    for d in dishes:
        kind, name = menus[d.restaurant_id].cuisine, _base(d.name)
        if name in seen:
            continue
        seen.add(name)
        if name in skip:
            late.append(d)
        elif len(out.get(kind, [])) < each and (kind in out or len(out) < groups):
            out.setdefault(kind, []).append(d)
    if not out and late:  # everything was shown before: show it again rather than nothing
        return _cards(user, late, groups, each)
    return [{"name": kind, "dishes": [search.dish_out(d, menus[d.restaurant_id], user).model_dump() | {"restaurant_name": menus[d.restaurant_id].name}
                                      for d in found]} for kind, found in out.items()]


def _open_dishes(user, places=None) -> list:
    """Every dish that is open now, safe for this user and inside the limits they gave, best rated first."""
    rules, said = remember(user)
    most, latest = said.get("max_total"), said.get("max_eta_minutes")
    out = []
    for r in places or catalog().restaurants.values():
        if r.city == user.city and geo.open_now(r, user):
            travel = geo.travel_minutes(r, user)
            out += [d for d in catalog().menus[r.id] if not blocked_reasons(d, rules) and (not most or d.price <= most)
                    and (not latest or d.prep_minutes + travel <= latest)]
    return sorted(out, key=lambda d: (-d.rating, d.price, d.id))


def answer(user, text: str, wished: wish.Wish, language: str, before: str = "") -> tuple[str, list[dict]] | None:
    """(a sentence, dishes in groups), or None if this message asks for something else. `before` is what Genie said lately."""
    t = _plain(text)
    named, similar, left = search._named_restaurants(t, user.city)
    drink = bool(_DRINK.search(left)) and not basic.wanted_words(left)
    if _NOT_MINE.search(t) or similar and not named or not (drink or _ASKS.search(t) or _SUGGEST.search(t) and not named):
        return None
    says = _SAYS[language.split()[0]]
    dishes = _open_dishes(user, named)
    if not dishes:
        asleep = None if named else night.answer(user, "something to eat", wish.Wish(), language)
        return (asleep, []) if asleep else None
    if drink:
        first = ["Desserts", "Street Food", "Healthy"]
        light = sorted((d for d in dishes if d.spice_level <= 2), key=lambda d: first.index(c) if (c := catalog().restaurants[d.restaurant_id].cuisine) in first else 9)
        return says["drink"].format(city=user.city), _cards(user, light or dishes, 2, 3)
    words, cuisine = search._words(basic.wanted_words(left)), basic.cuisine_in(left)
    meat = re.search(r"\bnon[\s-]*veg", left)
    fits = [d for d in dishes if words <= search._have(d.id) and (not meat or d.veg_type == "nonveg")
            and (words or not cuisine or catalog().restaurants[d.restaurant_id].cuisine == cuisine)
            and (wished.min_spice is None or d.spice_level >= wished.min_spice) and (wished.max_spice is None or d.spice_level <= wished.max_spice)]
    if not fits:
        return None  # sold but closed, blocked, or not here: Genie looks it up and gives the reason
    what = named[0].name if named else basic.wanted_words(left).title() or cuisine
    if what:
        return says["only"].format(what=what), _cards(user, fits, 3, 6)
    more = _OTHER.search(t) and before
    return says["more" if more else "all"].format(city=user.city), _cards(user, fits, 4, 2, before if more else "")


def instead(user, text: str, proposed: list[str]) -> list[dict]:
    """The dish asked for is not to be had: what Genie would pick, then what shares a word with the wish."""
    words = search._words(basic.wanted_words(text))
    near = sorted(_open_dishes(user), key=lambda d: (d.id not in proposed, -len(words & search._have(d.id))))
    return _cards(user, near, 3, 2)


def in_words(groups: list[dict]) -> str:
    return ", ".join(f"{d['name']} from {d['restaurant_name']} (Rs {d['price']})" for g in groups for d in g["dishes"])


def on_menus(city: str) -> str:
    """The names of all dishes in a city, so that the model knows what exists."""
    return ", ".join(sorted({_base(d.name) for r in catalog().restaurants.values() if r.city == city for d in catalog().menus[r.id]}))


def promises_a_drink(said: str) -> bool:
    """A model once offered lassi, juice and chai. "No drinks here" is fine."""
    return any(_DRINK.search(s) and not re.search(r"\b(?:no|not|nahi|nahin|none|sorry|without)\b|n't\b", s) for s in re.split(r"[.!?\n]", _plain(said)))
