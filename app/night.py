"""When every kitchen in the city is closed. Code answers, not the model: it is quick, free and never gets the hour wrong."""
import re

from . import basic, geo, search
from .catalog import catalog
from .contract import remember
from .guard import blocked_reasons

_HUNGRY = re.compile(r"\b(?:hungry|starving|food|crav\w*|meal|dinner|snacks?|lunch|breakfast|khana|khaana|bhook\w*|bhukh\w*|kuch|something)\b")
# Default-deny: besides dishes, cuisines and numbers, a wish for food uses only these words. One other word ("when",
# "cancel", "stale", "nahi", "but") and Genie answers instead.
_WISH = set("""hi hello hey genie please pls plz yaar bhai i m am d ll we me us a an some something for of from at in to and with now right tonight
    want wanna need get give gimme send order have eat like would feel feeling so very really super hungry starving crave craving cravings
    food meal dinner lunch breakfast snack snacks plate plates one two three four five ek do teen char
    veg vegetarian vegan jain nonveg non eggetarian shakahari pure under below within max upto up budget rs rupees rupaye inr min mins minutes
    andar ke ka ki se mein tak kam mujhe mujhko hai ho chahiye chahie kuch khana khaana khane ko bhook bhookh bhuk bhukh lagi lag rahi raha
    dena de dijiye mangwa mangwao mangao karo kar karna mann aaj abhi bahut bohot spicy mild hot teekha tikha masaledar
    chinese south north indian street healthy light seafood dessert desserts sweet meetha""".split())

_LINES = {
    "English": ("You are the only one awake! 🌙 Every kitchen in {city} is fast asleep. Hold on to that{dish} craving: "
                "{place} wakes up at {time}, just for you. 😄",
                "You are up before the chefs! ☀️ Hold on to that{dish} craving a little longer: {place} wakes up at {time}, just for you. 😄"),
    "Hinglish": ("Itni raat ko sirf aap jaag rahe hain! 🌙 {city} ki saari kitchens so rahi hain. Apni{dish} craving sambhal ke rakhiye: "
                 "{place} {time} par khulega, sirf aapke liye. 😄",
                 "Aap toh chefs se bhi pehle uth gaye! ☀️ Apni{dish} craving thodi der sambhal ke rakhiye: {place} {time} par khulega, sirf aapke liye. 😄"),
    "Hindi": ("इतनी रात को सिर्फ़ आप जाग रहे हैं! 🌙 {city} की सारी रसोइयाँ सो रही हैं। अपनी{dish} क्रेविंग सँभाल कर रखिए: "
              "{place} {time} पर खुलेगा, सिर्फ़ आपके लिए। 😄",
              "आप तो शेफ़ से भी पहले उठ गए! ☀️ अपनी{dish} क्रेविंग थोड़ी देर सँभाल कर रखिए: {place} {time} पर खुलेगा, सिर्फ़ आपके लिए। 😄"),
}


def wish_for(text: str, city: str) -> tuple[str, list, list, str]:
    """(the message without restaurant names, restaurants named, only similar ones, dish words): "Dosa Junction 98" is no dosa."""
    named, similar, left = search._named_restaurants(basic.to_latin(text.lower().replace("’", "'")), city)
    return left, named, similar, basic.wanted_words(left)


def answer(user, text: str, wished, language: str) -> str | None:
    """A playful "not yet" with the first kitchen to open, or None if anything is open or this is not plainly a wish for food."""
    here = [r for r in catalog().restaurants.values() if r.city == user.city and r.is_open]
    if any(geo.open_now(r, user) for r in here):
        return None
    left, named, similar, dish = wish_for(text, user.city)
    if similar and not named:
        return None  # "Spice House 7" does not exist: that is a different answer
    cuisine = basic.cuisine_in(left)
    plain = re.sub(r"\ballergic to [^,.;!?]*", " ", left) if wished.allergens else left
    if not {w for w in re.findall(r"[^\W\d_]+", plain)} <= _WISH | set(basic.dish_words(plain).split()) or not (
            named or dish or cuisine or wished.max_total or wished.min_spice or wished.max_spice or _HUNGRY.search(plain)):
        return None
    rules, limits = remember(user)
    if wished.allergens and rules.untracked:
        return None  # Genie must say that the menus do not track it
    most, words = limits.get("max_total"), search._words(dish)

    meat = re.search(r"\bnon[\s-]*veg", plain)

    def fits(d) -> bool:
        return (not blocked_reasons(d, rules) and words <= search._have(d.id)
                and (not meat or d.veg_type == "nonveg")
                and (not most or d.price * (wished.quantity or 1) <= most)
                and (wished.min_spice is None or d.spice_level >= wished.min_spice)
                and (wished.max_spice is None or d.spice_level <= wished.max_spice))

    pool = [r for r in named or here if r.is_open and (dish or not cuisine or r.cuisine == cuisine)
            and any(fits(d) for d in catalog().menus[r.id])]
    if not pool:  # nothing fits even when they open: Genie explains that instead
        return None
    first = min(pool, key=lambda r: (geo.minutes_until_open(r, user), -r.rating))
    place, opens = first.name, geo.opening_time(first)
    night, morning = _LINES[language.split()[0]]
    return (morning if 5 <= geo.clock_for(user).hour < 18 else night).format(
        city=user.city, dish=f" {dish}" if dish else "", place=place, time=opens)
