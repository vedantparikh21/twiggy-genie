"""When every kitchen in the city is closed. Code answers, not the model: it is quick, free and never gets the hour wrong."""
import re

from . import basic, geo, reminders, search
from .catalog import catalog
from .contract import remember
from .guard import blocked_reasons

_HUNGRY = re.compile(r"\b(?:hungry|starving|food|eat|crav\w*|meal|dinner|snacks?|lunch|breakfast|order|khana|khaana|bhook\w*|bhukh\w*|kuch|something)\b")
_NOT_FOOD = re.compile(r"\b(?:cancel|remove|delete|hata\w*|swap|replace|change|track|where|kahan|status|refund|my order|the order|last order)\b"
                       r"|^\s*(?:is|are|does|did|was|why|how|what|which|who)\b")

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


def answer(user, text: str, wished, language: str) -> str | None:
    """A playful "not yet" with the first kitchen to open, or None if anything is open or this is not a wish for food."""
    here = [r for r in catalog().restaurants.values() if r.city == user.city and r.is_open]
    t = basic.to_latin(text.lower().replace("’", "'"))
    dish, cuisine = basic.wanted_words(text), basic.cuisine_in(text)
    if any(geo.open_now(r, user) for r in here) or _NOT_FOOD.search(t) or not (
            dish or cuisine or wished.clauses() or wished.min_spice or wished.max_spice or _HUNGRY.search(t)):
        return None
    named, similar, _ = search._named_restaurants(t, user.city)
    if similar and not named:
        return None  # "Spice House 7" does not exist: that is a different answer
    rules, _ = remember(user)
    pool = [r for r in named or here if r.is_open and any(not blocked_reasons(d, rules) for d in catalog().menus[r.id])]
    if cuisine and not dish and not named:
        pool = [r for r in pool if r.cuisine == cuisine]
    if not pool:
        return None
    first = min(pool, key=lambda r: (geo.minutes_until_open(r, user), -r.rating))
    place, opens = first.name, geo.opening_time(first)
    if dish and not named:
        found = reminders.look(user, dish)
        if found["state"] != "closed":  # sold nowhere here, or unsafe for this user: Genie explains that instead
            return None
        place, opens = found["restaurant"], found["opens"]
    night, morning = _LINES[language.split()[0]]
    return (morning if 5 <= geo.clock_for(user).hour < 18 else night).format(
        city=user.city, dish=f" {dish}" if dish else "", place=place, time=opens)
