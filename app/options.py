"""What can I get? Code answers this from the menus, so Genie can never offer food that nobody sells.

It only shows dishes, it changes nothing. So a message read too widely costs a list, never a wrong order.
But a list has to be what they asked for: "only South Indian" shows South Indian, or Genie reads the message."""
import difflib
import re

from . import basic, geo, night, search, wish
from .catalog import catalog
from .contract import remember
from .guard import Rules, blocked_reasons, diet_violation
from .hindi import has_devanagari, romanise, to_latin

# No menu in the dataset has a drink.
_DRINK = (r"\b(?:drinks?|beverages?|juices?|lassi|chai|tea|coffee|sharbath?|sherbet|(?:milk ?)?shakes?|smoothies?|sodas?|cola|coke|pepsi"
          r"|lemonade|nimbu|neembu|butter ?milk|chaas|thandai|beer|wine|water|paani(?! ?puri)|pani(?! ?puri)|peen[aei]|pine k[ao])\b")
# Food people often ask for. `unsold` drops whatever does turn out to be on a menu.
_ELSEWHERE = (r"\b(?:pizzas?|burgers?|pastas?|sandwich(?:es)?|sushi|momos?|shawarmas?|tacos?|burritos?|fries|maggi|ramen|steaks?|hot ?dogs?|ice ?creams?|cakes?"
              r"|pastry|pastries|donuts?|doughnuts?|kebabs?|samosas?|kachoris?|jalebis?|kulfi|nuggets|wraps?|soups?|waffles?|pancakes?|omelett?es?)\b")
_ASKS = re.compile(
    r"\b(?:what|which|any|other|more|show|see|list|tell|kya|koi|kuch|kuchh|aur|kaun\w*|bata\w*|dikha\w*|batlao)\b[^.!?]{0,45}\b(?:choices?|menu|available|milega|milta|milti|ideas?|preference)\b"
    r"|\b(?:ideas?|menu|preference) (?:de|do|bata\w*|dikha\w*|kya)\b|\bkya[ -]kya\b|\boptions?\b|\b(?:suggest\w*|recommend\w*)\b"
    r"|\bwhat (?:all )?(?:do|can|should) (?:you|i|we) (?:have|get|eat|order|serve|sell|offer|try)\b|\bwhat(?:'s| is| else is) (?:there|open|on the menu)\b"
    r"|\bshow me what\b|\bwhat else\b")
# Weaker signs. They count only if the message names a dish, a cuisine or a place, or has no word that code does not know:
# "show me poha" and "show me my past orders" are for Genie.
_SHOWS = re.compile(r"\b(?:show|list|dikha\w*)\b|\b(?:which|kaun\w*)\b.*\b(?:cheapest|sast[aei])\b|\b(?:cheapest|sast[aei])\b.*\bk(?:aun\w*|ya)\b")
_MENU = re.compile(r"\bmenu\b")
_ORDERS = re.compile(r"\border\b|^show me again\b|\b(?:kar|mangwa|bhej|la) (?:do|dijiye|dijie)\b|(?<!menu )(?<!list )(?<!options )(?<!option )\bde (?:do|dijiye|dijie)\b")
_BESIDE = set("""menu show list dikha dikhao dikhaiye dikhana dikhado kuch kuchh kya sab sabhi available your what which who sabse
    veg nonveg non vegetarian egg spicy teekha tikha mild item option choice idea bata batao bataiye batana pehle pahle bhai yaar please dijiye dijie sakta sakte sakti mil milega
    kaun kaunsa kaunse sa si wala wale wali hain ho hoon mujhko mere hame hamko sirf bas all full whole whats is there you mai main aap ek kam karo ki ko pura poora abhi ba""".split())  # "ba": search._words cuts the s of "bas"
_OF_THOSE = re.compile(r"\b(?:ones?|wal[aei]|kaun\w*|which)\b(?!.*\b(?:khana|food|menu|thing|dish(?:es)?|options?)\b)")
_ABOVE = re.compile(r"\b(?:above|over|more than|at least|between|upar|zyada)\b.*\d|\d.*\b(?:upar|zyada)\b(?! (?:nahi|nahin|mat|na)\b)")
_CHEAP = re.compile(r"\b(?:cheapest(?: first)?|lowest price|(?:sabse )?sast[aei])\b")
# "only" with a word that code does not know: a list of everything would be the wrong answer
_ONLY = re.compile(r"\b(?:only|just|sirf|bas)\s+(?:the |some |mujhe |me |mein )?([^\s,.!?]+)|([^\s,.!?]{4,}) (?:options?|khana|food)\b")
_ONLY_WHAT = set("""show tell give list see what whats which available menu options option choices ideas bata batao bataiye batana dikha dikhao dikhaiye dikhana kya kuch veg vegetarian nonveg non
    food khana open spicy mild teekha tikha under within sabse sasta saste sasti cheapest other more some different another good better best new nice quick fast cheap light tasty
    your this that these those have want need from with koi aur doosra doosre dusra dusre abhi mujhe aapke unke mere vegan eggetarian jain full whole what's today's tell order best liye logon
    aapka aapki apna apne tumhara tera zara jara accha achha acche achhe badhiya thoda unko entire complete evening morning afternoon night midnight yummy delicious filling special
    shakahari eggless egg dairy gluten peanut nut free safe allowed right""".split())
_OTHER = re.compile(r"\b(?:other|more|else|another|aur|doosr\w+|dusr\w+)\b")
# These ask for something else, whatever other words are there. Genie reads them; when it searches, its finds become cards too.
_NOT_MINE = re.compile(
    r"\b(?:cancel\w*|track\w*|status|remove|delete|hata\w*|refund|cart|swap|replace|change|badal\w*|allerg\w*|address|city|preview|receipt|bill|map|photos?|ordered|why|kyon|kyun?|remind\w*|ping|notify|pay\w*)\b")
_ACTS_OR_REFERS = re.compile(
    r"\b(?:add|make (?:it|that|them)|just (?:order|get|give)|place|take|i'?ll have|suggested|recommended|(?:suggest|recommend) kiya|whatever|your (?:suggestion|recommendation)s?"
    r"|cheaper|less|milder|faster|quicker|(?:and|then|aur) order|order (?:the|a)|delivery"
    r"|first|second|third|last|pehl[aei](?! (?:bata|dikha))|(?<!koi )(?:doosr[aei]|dusr[aei])|teesr[aei]|options? \d(?!\d)|these|those|this|that|them|fine|choose|contains?"
    r"|(?:my|mer[aei]) order|order (?:mein|me|kiya|kya)|maine|isme\w*|in (?:the|my|it|a)|hot[aei]|hua)\b")
_NOT = re.compile(r"\b(?:forget|leave|skip|chhodo|no|not|nahi|nahin|mat|without|except|but|other than|avoid|bina|alawa|instead)\b|n't\b")
_MEAL = re.compile(r"\b(?:lunch|dinner|breakfast|meal|food|khana|nashta|snacks?)\b")
# How food should be, not what it is: a search for one of these finds no dish name, and that is no refusal.
_KIND_OF_FOOD = set("high protein comfort halka halki light heavy filling homely tasty fresh simple warm quick hearty nashta naashta snack".split())
# Words beside an unsold food that ask for nothing more: "kuch peene ka mann hai, kya options hai?"
_ASKING = search._words("hungry thirsty cup glass bottle option idea menu choice preference mann ichcha milega milta milti milegi yaar chalega sorry actually kya koi kuchh bata batao dikhao") | {"available"}
_ANYTHING = re.compile(r"\b(?:whatever|anything|closest|nearest|similar|kuch bhi|koi bhi|up to you|you choose|surprise me)\b")
_PARTS = re.compile(r"\b(?:or|and|with|plus|aur|ya|ek|a|an|one|two|three|\d+)\b|[,&+;.!?]")


def _full_names(words: set[str]) -> bool:
    return any(search._words(_base(d.name)) <= words for d in catalog().dishes.values())


def unsold(text: str) -> tuple[str, str, str]:
    """(a food nobody sells, "drink" or "food", the rest of the wish). "masala chai and a dosa" -> chai, drink, "dosa".
    The words around such a food describe it, so "masala chai" is no wish for masala dosa."""
    food = kind = ""
    rest = []
    for part in _PARTS.split(text):
        gone = re.search(_DRINK, part) or next((m for m in re.finditer(_ELSEWHERE, part) if not search._words(m[0]) <= search._vocabulary()), None)
        if gone and not food:
            food, kind = gone[0], "drink" if re.fullmatch(_DRINK, gone[0]) else "food"
        if not gone or _full_names(search._words(part)):  # speech has no commas: "masala dosa chai"
            rest.append(part)
    return food, kind, ", ".join(rest)


def _alike(a: str, b: str) -> bool:
    return len(a) > 3 and difflib.SequenceMatcher(None, a, b).ratio() >= .75


def is_substitute(user, asked: str, denied: set[str], dish_id: str) -> bool:
    """They named a food that is not to be had, and this dish is something else. `asked`: the message without what they
    do not want. `denied`: words of searches that found nothing."""
    dish = catalog().dishes.get(dish_id)
    if not dish or _ANYTHING.search(asked):
        return False
    named, _, asked = search._named_restaurants(romanise(asked).lower(), user.city)
    denied = denied - _KIND_OF_FOOD

    def is_denied(text):
        return any(w in denied or any(_alike(w, x) for x in denied) for w in search._words(text) - _KIND_OF_FOOD)
    if any(r.id == dish.restaurant_id for r in named) or not (unsold(asked)[0] or is_denied(asked)):
        return False
    rest = re.sub(r"\b(?:gol ?gappa|puchka|gup ?chup)s?\b", "pani puri", unsold(asked)[2])
    base, have = search._words(_base(dish.name)), search._have(dish_id)
    if catalog().restaurants[dish.restaurant_id].cuisine == basic.cuisine_in(rest):
        return False
    for part in _PARTS.split(rest):
        words, tokens = search._words(basic.wanted_words(part)), re.findall(r"[a-z]{2,}", part)
        joined = tokens + ["".join(tokens[i:i + 2]) for i in range(len(tokens) - 1)]  # "ras malai", "panipuri"
        named = search._words(part)
        # "idly" is Idli Sambar, but one shared word is not enough: "chicken biryani" is no Butter Chicken
        spelled = named and all(any(_alike(w, b) for b in base) for w in named) or all(any(_alike(w, b) for w in named) for b in base) \
            or any(_alike(j, "".join(re.findall(r"[a-z]+", _base(dish.name).lower()))) for j in joined)
        taste = wish.read(part)  # "something spicy and a coke": the spicy dish is what they asked for
        if words and words <= have or base <= search._words(part) or spelled \
                or (taste.min_spice or taste.max_spice or _MEAL.search(part)) and not is_denied(part):
            return False
    return True


# Their own diet blocks the dish, but it may not be for them. One tap opens this one order; nothing they or a model writes does.
FRIEND = {
    "English": ("\n{dish} does not fit your own diet. Is it a treat for a friend? 🤝", "Yes, it's for a friend",
                "Friend mode is on for this one order: you will see a note on the receipt. Allergies still count. Tap one, or tell me which.",
                "Friend mode is on for this one order. Allergies still count. What would your friend like?",
                "Noted. Nothing like that fits here, though. What else would your friend like?", "Noted, that counts for your friend too. Tap here to see what fits.",
                "Got it, a treat for your friend! Tap here to see what fits."),
    "Hinglish": ("\n{dish} aapki diet mein nahi aata. Kya kisi dost ke liye hai? 🤝", "Haan, dost ke liye hai",
                 "Sirf is order ke liye friend mode on hai: receipt par note dikhega. Allergy ka dhyan ab bhi rakha jayega. Tap kijiye, ya bataiye kaunsi.",
                 "Sirf is order ke liye friend mode on hai. Allergy ka dhyan ab bhi rakha jayega. Aapke dost ko kya pasand hai?",
                 "Theek hai. Par vaisa kuch yahan nahi hai. Aapke dost ko aur kya pasand hai?", "Theek hai, iska dhyan bhi rakha jayega. Dekhne ke liye yahan tap kijiye.",
                 "Theek hai, dost ke liye! Dekhne ke liye yahan tap kijiye."),
    "Hindi": ("\n{dish} आपकी डाइट में नहीं आता। क्या किसी दोस्त के लिए है? 🤝", "हाँ, दोस्त के लिए है",
              "सिर्फ़ इस ऑर्डर के लिए फ़्रेंड मोड चालू है: रसीद पर नोट दिखेगा। एलर्जी का ध्यान अब भी रखा जाएगा। डिश टैप कीजिए, या बताइए कौन सी।",
              "सिर्फ़ इस ऑर्डर के लिए फ़्रेंड मोड चालू है। एलर्जी का ध्यान अब भी रखा जाएगा। आपके दोस्त को क्या पसंद है?",
              "ठीक है। पर वैसा कुछ यहाँ नहीं है। आपके दोस्त को और क्या पसंद है?", "ठीक है, इसका भी ध्यान रखा जाएगा। यहाँ टैप कीजिए।",
              "ठीक है, दोस्त के लिए! देखने के लिए यहाँ टैप कीजिए।"),
}

_SAYS = {
    "English": {"drink": "No kitchen in {city} sells drinks, sorry! These are sweet or light instead. Tap one, or tell me what you like.",
                "food": "No kitchen in {city} makes {what}, sorry! These come closest. Tap one, or tell me what you like.",
                "only": "Here is what I found for {what}. Tap one, or tell me which.",
                "cheap": "{what}: the cheapest first. Tap one, or tell me which.",
                "see": "Show me only {what} options",
                "more": "Here are some more ideas from open kitchens in {city}. Tap one, or tell me what you like.",
                "all": "Here is what you can get in {city} right now. Tap one, or tell me what you like."},
    "Hinglish": {"drink": "Sorry, {city} ki kisi kitchen mein drinks nahi milte! Inki jagah kuch meetha ya halka dekhiye. Tap kijiye, ya bataiye kya pasand hai.",
                 "food": "Sorry, {city} ki kisi kitchen mein {what} nahi milta! Ye sabse kareeb hain. Tap kijiye, ya bataiye kya pasand hai.",
                 "only": "{what} ke liye ye options hain. Tap kijiye, ya bataiye kaunsa chahiye.",
                 "cheap": "{what}: sabse sasta sabse pehle. Tap kijiye, ya bataiye kaunsa chahiye.",
                 "see": "Sirf {what} ke options dikhao",
                 "more": "{city} ki khuli kitchens se kuch aur options. Tap kijiye, ya bataiye kya pasand hai.",
                 "all": "{city} mein abhi ye sab mil sakta hai. Tap kijiye, ya bataiye kya pasand hai."},
    "Hindi": {"drink": "माफ़ कीजिए, {city} की किसी रसोई में ड्रिंक्स नहीं मिलते! इनकी जगह कुछ मीठा या हल्का देखिए। टैप कीजिए, या बताइए क्या पसंद है।",
              "food": "माफ़ कीजिए, {city} की किसी रसोई में {what} नहीं मिलता! ये सबसे क़रीब हैं। टैप कीजिए, या बताइए क्या पसंद है।",
              "only": "{what} के लिए ये ऑप्शन हैं। टैप कीजिए, या बताइए कौन सा चाहिए।",
              "cheap": "{what}: सबसे सस्ता सबसे पहले। टैप कीजिए, या बताइए कौन सा चाहिए।",
              "see": "सिर्फ़ {what} के ऑप्शन दिखाओ",
              "more": "{city} की खुली रसोइयों से कुछ और ऑप्शन। टैप कीजिए, या बताइए क्या पसंद है।",
              "all": "{city} में अभी ये सब मिल सकता है। टैप कीजिए, या बताइए क्या पसंद है।"},
}

# A tap has no language of its own, so the answer keeps the one of the chat.
TAPPED = {
    "English": ("Added {dish}. Please check the receipt and say yes to order.",
                "{dish} is at {place}, but your cart is from {other}, and one order comes from one kitchen. Shall I empty the cart and start with this one?",
                "Yes, start a new cart"),
    "Hinglish": ("{dish} add ho gaya. Receipt dekh lijiye, order karne ke liye haan boliye.",
                 "{dish} {place} mein milta hai, par aapka cart {other} ka hai, aur ek order ek hi kitchen se aata hai. Kya cart khaali karke isse shuru karun?",
                 "Haan, naya cart"),
    "Hindi": ("{dish} जोड़ दिया है। रसीद देख लीजिए, ऑर्डर करने के लिए हाँ कहें।",
              "{dish} {place} में मिलता है, पर आपका कार्ट {other} का है, और एक ऑर्डर एक ही रसोई से आता है। क्या कार्ट ख़ाली करके इससे शुरू करूँ?",
              "हाँ, नया कार्ट"),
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


def _by_dish(user, dishes: list, title: str = "") -> list[dict]:
    """They named the dish, so now the places differ: every kitchen that makes it, at most 12 cards in all."""
    menus, seen = catalog().restaurants, set()
    out: dict[str, list] = {}
    for d in dishes:
        name = _base(d.name)
        if (name, d.restaurant_id) not in seen:
            seen.add((name, d.restaurant_id))
            out.setdefault(title or name, []).append(d)
    each = max(2, 12 // max(len(out), 1))
    return [{"name": name, "dishes": [search.dish_out(d, menus[d.restaurant_id], user).model_dump() | {"restaurant_name": menus[d.restaurant_id].name}
                                      for d in found[:each]]} for name, found in list(out.items())[:6]]


def plates(text: str) -> int:
    """How many of a dish they want. "3 options" is not three plates."""
    return wish.read(re.sub(r"\b\w+ (?:more |other |aur )?(?:options?|ideas?|choices?)\b", " ", _plain(text))).quantity or 1


def _open_dishes(user, places=None, count: int = 1, any_diet: bool = False) -> list:
    """Every dish that is open now, safe for this user and inside the limits they gave, best rated first."""
    rules, said = remember(user)
    if any_diet:  # but a diet they said that is not their own is the friend's, or theirs for today
        rules = Rules(said["diet"] if said.get("diet") not in (None, user.diet) else "nonveg", rules.allergens, rules.untracked)
    most, latest = said.get("max_total"), said.get("max_eta_minutes")
    out = []
    for r in places or catalog().restaurants.values():
        if r.city == user.city and geo.open_now(r, user):
            travel = geo.travel_minutes(r, user)
            out += [d for d in catalog().menus[r.id] if not blocked_reasons(d, rules) and (not most or d.price * count <= most)
                    and (not latest or d.prep_minutes + travel <= latest)]
    return sorted(out, key=lambda d: (-d.rating, d.price, d.id))


def answer(user, text: str, wished: wish.Wish, language: str, before: str = "") -> tuple[str, list[dict]] | None:
    """(a sentence, dishes in groups), or None if this message asks for something else. `before` is what Genie said lately."""
    t = _plain(text)
    named, similar, left = search._named_restaurants(t, user.city)
    food, kind, rest = unsold(left)
    taste = wish.read(rest)
    # Code says "not sold here" only if that is all they asked for. One word it does not know, and Genie reads the message.
    gone = food and not (search._words(rest) - _ASKING or has_devanagari(rest) or basic.cuisine_in(rest)
                         or taste.min_spice or taste.max_spice or _MEAL.search(rest) or _NOT.search(left) or wish.sets_quantity(t))
    skip, rest = search._unwanted(rest)  # "paneer nahi, aur kya hai?"
    words, cuisine = search._words(basic.wanted_words(rest)), basic.cuisine_in(rest)
    cheap = _CHEAP.search(t)
    unknown = search._words(romanise(_CHEAP.sub(" ", rest))) - _BESIDE - search._words(basic.wanted_words(rest))
    shows = _SHOWS.search(t) and (words or cuisine or named or not unknown) or _MENU.search(t) and (named or cuisine or not unknown)
    asks = (_ASKS.search(t) or shows and not _ORDERS.search(t)) and not _ACTS_OR_REFERS.search(_CHEAP.sub(" ", t)) \
        and not (food or (words or cuisine or shows and not (taste.min_spice or taste.max_spice)) and _NOT.search(wish._MONEY.sub(" ", rest)))
    if before and not (words or cuisine or named) and (cheap or taste.min_spice or taste.max_spice) and _OF_THOSE.search(t):
        return None  # "which one is the cheapest?" is about the dishes just shown
    if _ABOVE.search(t) and not wished.max_total or not words and len({c for w, c in basic._CUISINES.items() if re.search(rf"\b{w}", rest)}) > 1:
        return None  # "above 300", "chinese and south indian": more than these cards can answer
    if _NOT_MINE.search(t) or similar and not named or not (gone or asks) or wished.allergens and remember(user)[0].untracked:
        return None  # an allergy that no menu tracks needs a word about it, not a list
    says = _SAYS[language.split()[0]]
    dishes = [d for d in _open_dishes(user, named, plates(text)) if not any(s <= search._have(d.id) for s in skip)]
    if not dishes:
        asleep = None if named or kind == "food" else night.answer(user, "something to eat", wish.Wish(), language)
        return (asleep, []) if asleep else None
    if gone and kind == "food":
        return says["food"].format(city=user.city, what=food), instead(user, left, [])
    if gone:
        first = ["Desserts", "Street Food", "Healthy"]
        light = sorted((d for d in dishes if d.spice_level <= 2), key=lambda d: first.index(c) if (c := catalog().restaurants[d.restaurant_id].cuisine) in first else 9)
        return says["drink"].format(city=user.city), _cards(user, light or dishes, 2, 3)
    meat = re.search(r"\bnon[\s-]*veg", left)
    veg = not meat and re.search(r"\bveg\b", left)
    egg = re.search(r"\b(?:anda|ande)\b", left)
    fits = [d for d in dishes if words <= search._have(d.id) and (not meat or d.veg_type == "nonveg") and (not veg or d.veg_type == "veg") and (not egg or d.veg_type == "egg")
            and (words or not cuisine or catalog().restaurants[d.restaurant_id].cuisine == cuisine)
            and (wished.min_spice is None or d.spice_level >= wished.min_spice) and (wished.max_spice is None or d.spice_level <= wished.max_spice)]
    if not fits:
        return None  # sold but closed, blocked, or not here: Genie looks it up and gives the reason
    what = named[0].name if named else basic.wanted_words(rest).title() or cuisine
    if not what and any(search._words(romanise(m[1] or m[2])) - _BESIDE - search._words(" ".join(_ONLY_WHAT)) for m in _ONLY.finditer(t)):
        return None
    if cheap:
        fits.sort(key=lambda d: (d.price, -d.rating, d.id))
        what = what or user.city
        return says["cheap"].format(what=what), _by_dish(user, fits, what)
    if words:
        return says["only"].format(what=what), _by_dish(user, fits)
    if what:
        return says["only"].format(what=what), _cards(user, fits, 3, 12)
    more = _OTHER.search(t) and before
    groups = _cards(user, fits, 6, 3, before if more else "")
    return says["more" if more else "all"].format(city=user.city), [g | {"see": says["see"].format(what=g["name"])} for g in groups]


# What people feel like at an hour (until this one): it only decides which tiles come first.
_MOODS = [(5, "Midnight craving?", ["Street Food", "Chinese", "Desserts"]), (12, "Good morning!", ["South Indian", "Healthy"]),
          (16, "Lunch time!", ["North Indian", "Biryani", "South Indian"]), (19, "Snack time!", ["Street Food", "Desserts", "Chinese"]),
          (23, "Dinner time!", ["Biryani", "North Indian", "Seafood"]), (24, "Midnight craving?", ["Street Food", "Chinese", "Desserts"])]


def shelf(user) -> dict:
    """The picture tiles on the first screen: one dish per cuisine that is open now and safe for this user, led by what suits the hour."""
    mood, first = next((m, f) for until, m, f in _MOODS if geo.clock_for(user).hour < until)
    tiles = [{"cuisine": g["name"], "dish": g["dishes"][0]["name"]} for g in _cards(user, _open_dishes(user), 6, 1)]
    tiles.sort(key=lambda t: first.index(t["cuisine"]) if t["cuisine"] in first else 9)
    here = [r for r in catalog().restaurants.values() if r.city == user.city and r.is_open]
    is_open = sum(geo.open_now(r, user) for r in here)
    if not is_open:
        first = min(here, key=lambda r: geo.minutes_until_open(r, user))
        return {"title": f"It is {geo.clock_text(user)} and every kitchen in {user.city} is closed. The first one opens at {geo.opening_time(first)}.", "tiles": []}
    return {"title": f"{mood} {is_open} kitchen{'s are' if is_open > 1 else ' is'} open in {user.city} at {geo.clock_text(user)}", "tiles": tiles}


def found(user, dish_ids: list[str]) -> list[dict]:
    """What Genie's own search found, as cards: it talked about these dishes and added none."""
    return _cards(user, [catalog().dishes[i] for i in dish_ids], 3, 3)


def instead(user, text: str, proposed: list[str], said: str = "") -> list[dict]:
    """The dish asked for is not to be had: what Genie would pick or named, then what shares a word with the wish."""
    words = search._words(basic.wanted_words(text))
    near = sorted(_open_dishes(user, count=plates(text)), key=lambda d: (d.id not in proposed, _base(d.name).lower() not in said.lower(), -len(words & search._have(d.id))))
    return _cards(user, near, 3, 2)


_NO_WISH = re.compile(r"\bi (?:also |do |can |only |just )?eat\b|\b(?:eggs?|and[ae]) (?:(?:is|are|bhi|to) )*(?:ok|okay|fine|allowed|khat[aie]|chaleg[ai]|chalenge|theek)\b|\b(?:never|hate|dislike|stopped|sick|nafrat|where|(?:my|mer[aei]) [\w ]*order)\b|^(?:is|are|does)\b(?! there)")


def for_a_friend(user, text: str) -> str:
    """The dish they asked for, if only their own diet keeps it from them: a friend could eat it. "" if there is none.
    What an allergy blocks is never offered, and neither is what is not sold, closed or over their limits."""
    if _NOT.search(re.sub(r"\b(?:not|no) (?:(?:too|very|so|that|much) )*(?:spicy|spice|hot|teekha|tikha)\b|\b(?:zyada )?(?:teekha|tikha|spicy) (?:nahi|nahin|na|mat)\b", " ", t := _plain(text))) or _NOT_MINE.search(t) or _NO_WISH.search(t):
        return ""  # "I don't eat chicken", "where is my biryani": no treat for anyone
    diet = remember(user)[0].diet
    asked = _friends_dishes(user, text)
    if not asked or not all(diet_violation(d, diet) for d in asked):
        return ""  # something they can eat themselves fits too
    return _base(asked[0].name)


def treat(user, text: str, language: str) -> tuple[str, list[dict]]:
    """The user said it is for a friend, so now show what they had asked for."""
    dishes = _friends_dishes(user, text)
    return (FRIEND[language][2] if dishes else FRIEND[language][3]), _by_dish(user, dishes)


def _friends_dishes(user, text: str) -> list:
    t = _asked_plainly(text)
    named, _, left = search._named_restaurants(t, user.city)
    words, cuisine = search._words(basic.wanted_words(left)), basic.cuisine_in(left)
    meat, egg = re.search(r"\b(?:non[\s-]*veg\w*|meat)\b", left), re.search(r"\b(?:eggs?|anda|ande)\b", left)
    if not (words or cuisine or meat or egg):
        return []
    return [d for d in _open_dishes(user, named, plates(text), any_diet=True) if words <= search._have(d.id)
            and (words or not cuisine or catalog().restaurants[d.restaurant_id].cuisine == cuisine)
            and (not meat or d.veg_type == "nonveg") and (not egg or d.veg_type == "egg")]


def _asked_plainly(text: str) -> str:
    """The message without what they do not want: "no egg please" asks for no egg."""
    t = _plain(text)
    return basic._AVOIDED.sub(" ", re.sub(r"\b\w+(?: \w+)? (?:nahi|nahin|mat)\b", " ", t))


def in_words(groups: list[dict]) -> str:
    return ", ".join(f"{d['name']} from {d['restaurant_name']} (Rs {d['price']})" for g in groups for d in g["dishes"])


def on_menus(city: str) -> str:
    """The names of all dishes in a city, so that the model knows what exists."""
    return ", ".join(sorted({_base(d.name) for r in catalog().restaurants.values() if r.city == city for d in catalog().menus[r.id]}))


def promises_a_drink(said: str) -> bool:
    """A model once offered lassi, juice and chai. "No drinks here" is fine."""
    return any(re.search(_DRINK, s) and not re.search(r"\b(?:no|not|nahi|nahin|none|sorry|without)\b|n't\b", s) for s in re.split(r"[.!?\n]", _plain(said)))
