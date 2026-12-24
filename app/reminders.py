""""Ping me when khichdi is available."

Dishes come and go with opening hours, so code can say exactly when one is back. The page asks for due
pings; nothing here ever touches the cart."""
import re

from sqlalchemy import delete, select

from . import basic, geo, search
from .catalog import catalog
from .contract import remember
from .db import Chat, Reminder, Session
from .guard import blocked_reasons
from .hindi import to_latin

MOST = 5  # per user
_BACK = r"(?:(?:is|are|'s|becomes?|comes?|gets?)\s+)?(?:now |again )?(?:available|back|opens?|in stock|on (?:the |any )?menu)\b"
_HAVE = r"(?:(?:you|they|anyone|someone|any \w+|a restaurant) (?:have|has|get|gets|sells?)|there(?:'s| is| are))"


def _when(start: str) -> str:
    return rf"\b{start}\s+(?:{_HAVE}\s+([a-z' ]{{2,40}})|([a-z' ]{{0,40}}?)\s*\b{_BACK})"


_PING = r"\b(?:remind|ping|notify|alert) (?:me|us)\b"
_ASKS = [re.compile(p) for p in (
    rf"{_PING}([^.!?]{{0,60}}?){_when('(?:when(?:ever)?|once|as soon as|if)')}",
    rf"{_when('(?:when(?:ever)?|once|as soon as|if)')}[\s,]*(?:then |please |just )*{_PING}",
    # "tell me if khichdi is available" is a question about now, so no "if" here
    rf"\b(?:let (?:me|us) know|(?:tell|message|inform|text) (?:me|us))\s+{_when('(?:when(?:ever)?|once|as soon as)')}",
    r"([a-z ]{0,40})\bjab(?: bhi)?\b([a-z ]*?)\b(?:mil\w*|available|khul\w*|aa(?:ye|yega|jaye)\w*)\b[a-z ,]*?\b(?:bata\w*|yaad|remind|ping)\b[a-z ]*")]
_STOP = re.compile(r"\b(?:(?:stop|cancel|no more|remove|delete)\s+(?:(?:the|my|any|all|those|these|sending|giving|me)\s+)*(?:(?!order|it|and)\w+\s+)?"
                   r"|(?:don'?t|do not)\s+)(?:remind\w*|ping\w*|notif\w*|alert\w*)\b")
# "... so I can order two plates of it" is the reason for the ping, not a second request.
_WHY = re.compile(r"^[\s,]*(?:(?:so(?: that)?|because) (?:i|we)\b|to (?:order|get|buy|have|eat)\b).*?(?=[,.;!?]| and (?:cancel|make|remove|change|add|swap)\b|$)")
_NOT_A_DISH = set("it that this they them these those the a an some any my your you we i is are one again food something please s".split())


def _clean(text: str) -> str:
    return " ".join(to_latin(text.lower().replace("’", "'")).split())


def asks_to_stop(text: str) -> bool:
    return _STOP.search(_clean(text)) is not None


def cut_stop(text: str) -> tuple[str, str]:
    """("stop reminding me about khichdi", everything else the message says)."""
    t = _clean(text)
    m = re.search(_STOP.pattern + r"(?: (?:me|us)\b)?(?: (?:about|for|of|when|if|once|\d+ times)\b.*?(?=[,.;!?]| and | but |$))?", t)
    rest = f"{t[:m.start()]} {t[m.end():]}".strip(" ,.")
    if re.match(r"cancel|remove|delete", m[0]):  # "cancel my reminders and my order": one verb for both
        rest = re.sub(r"^(?:and |also |, ?)*(?:my|the) order(?= (?:too|also|please|as well)\b|[,.;!?]|$)", "cancel my order", rest)
    return m[0], rest


def read(text: str, earlier: list[str] = ()) -> tuple[list[str], str] | None:
    """(dishes to watch, everything else the message says), or None if it asks for no reminder. The dishes are those in
    the "when ... is available" part, else one named beside it, else one from the user's last messages."""
    t = _clean(text)
    m = next((m for p in _ASKS if (m := p.search(t))), None)
    if not m or re.search(r"\b(?:my|the|mera) order\b|\bdeliver", m[0]):
        return None
    rest = f"{t[:m.start()]} {_WHY.sub(' ', t[m.end():])}".strip(" ,.")
    parts = [g for g in reversed(m.groups()) if g]
    if parts and not basic.wanted_words(search._named_restaurants(parts[0], "")[2]) and (
            any(search._named_restaurants(parts[0], "")[:2])
            or re.search(r"\b(?:restaurants?|places?|kitchens?|in (?:it|this|that|them))\b", parts[0])):
        return None  # "when Dosa Junction opens", "if there are nuts in it": not about a dish
    for part in parts:
        if dishes := [d for x in re.split(r"\b(?:or|and|ya|aur)\b", part) if (d := basic.wanted_words(x))]:
            return list(dict.fromkeys(dishes)), rest
    named = [w for w in re.findall(r"[a-z]+", parts[0] if parts else "") if w not in _NOT_A_DISH]
    if named and search._words(" ".join(named)):
        return [" ".join(named)], rest  # "pizza": on no menu at all
    if dish := basic.wanted_words(rest):
        return [dish], ""  # "khichdi, ping me when available" asks for one thing, not two
    return [next((d for old in reversed(earlier) if (d := basic.wanted_words(old))), "")], rest


def look(user, dish: str) -> dict:
    """Where does this dish stand for this user, right now? `state` is open, closed, never, unsafe or unsold."""
    cat, wanted = catalog(), search._words(dish)
    rules, _ = remember(user)
    found = [(r, d) for r in cat.restaurants.values() if r.city == user.city for d in cat.menus[r.id] if wanted <= search._have(d.id)]
    safe = [(r, d) for r, d in found if not blocked_reasons(d, rules)]
    if not found:
        cities = sorted({r.city for r in cat.restaurants.values() for d in cat.menus[r.id] if wanted <= search._have(d.id)})
        return {"state": "unsold", "cities": cities}
    if not safe:
        return {"state": "unsafe", "why": "; ".join(sorted({x for _, d in found for x in blocked_reasons(d, rules)}))}
    if ready := [(r, d) for r, d in safe if geo.open_now(r, user)]:
        if hits := search.search(user, query=dish, limit=1).results:  # the one an order would pick: a dish has many prices
            return {"state": "open", "restaurant": hits[0].name, "name": hits[0].dishes[0].name, "price": hits[0].dishes[0].price}
        r, d = max(ready, key=lambda x: (x[1].rating, -x[1].price))
        return {"state": "open", "restaurant": r.name, "name": d.name, "price": d.price}
    later = [(geo.minutes_until_open(r, user), r) for r, _ in safe if r.is_open]
    if not later:
        return {"state": "never", "restaurant": safe[0][0].name}
    minutes, r = min(later, key=lambda x: x[0])
    return {"state": "closed", "restaurant": r.name, "minutes": minutes, "opens": geo.opening_time(r)}


def add(user, dish: str) -> tuple[str, bool]:
    """Set a reminder and say, honestly, when it can fire. False means it would never come, so none was set.
    Not for dishes that are open now: just order those."""
    now = look(user, dish)
    if now["state"] == "unsold":
        where = f" It is sold in {', '.join(now['cities'])}." if now["cities"] else ""
        return f"I would love to, but I would be waiting for ever: no restaurant in {user.city} has {dish} on its menu.{where}", False
    if now["state"] == "unsafe":
        return f"Every {dish} in {user.city} breaks your own rules ({now['why']}), so I will not ping you about it.", False
    if now["state"] == "never":
        return f"Only {now['restaurant']} sells {dish} here, and it is closed until further notice, so that ping would never come.", False
    why = f"{now['restaurant']} sells {dish}, but it is closed now and opens at {now['opens']}."
    if user.is_eval:  # guests live at 8 PM for ever
        return f"{why} As a guest it is always 8 PM for you, so that will not change. Sign up and I can really ping you.", False
    with Session.begin() as s:
        mine = list(s.scalars(select(Reminder).where(Reminder.user_id == user.id)))
        if dish not in {x.dish for x in mine}:
            if len(mine) >= MOST:
                return f"I am already watching {MOST} dishes for you, which is my limit. Remove one next to your cart first.", False
            s.add(Reminder(user_id=user.id, dish=dish))
    return f"{why} I will ping you the moment it opens: here while this page is open, otherwise on your next visit.", True


def stop(user, reminder_id: int) -> None:
    with Session.begin() as s:
        s.execute(delete(Reminder).where(Reminder.user_id == user.id, Reminder.id == reminder_id))


def stop_said(user, text: str) -> list[str]:
    """"Cancel my khichdi reminder" stops that one, "stop reminding me" stops them all. Returns what is still watched."""
    named, left = search._words(basic.dish_words(text)), []
    with Session.begin() as s:
        for x in s.scalars(select(Reminder).where(Reminder.user_id == user.id)):
            if not named or named & search._words(x.dish):
                s.delete(x)
            else:
                left.append(x.dish)
    return left


def check(user) -> dict:
    """Pings that are due (each is given once), what is still waited for, and when to ask again."""
    ready, waiting, soonest = [], [], 30.0
    with Session() as s:
        mine = list(s.scalars(select(Reminder).where(Reminder.user_id == user.id).order_by(Reminder.id)))
    for x in mine:
        now = look(user, x.dish)
        if now["state"] == "open":
            ready.append({"dish": x.dish, "order": f"{now['name']} from {now['restaurant']}", "text": f"{now['name']} is available now at {now['restaurant']}, Rs {now['price']}."})
            stop(user, x.id)
        else:
            waiting.append({"id": x.id, "dish": x.dish, "opens": now.get("opens")})
            soonest = min(soonest, now.get("minutes", 30) + 0.2)
    if ready:
        _say_in_chat(user, [x["text"] for x in ready])
    # The next opening time is known, so the page need not poll (and keep the free database awake).
    return {"ready": ready, "waiting": waiting, "check_again_in": round(soonest * 60)}


def _say_in_chat(user, texts: list[str]) -> None:
    """Keep the ping for a page that is reloaded. And a "yes" typed after it may mean the ping, so a receipt
    that was waiting can now only be ordered with its button or by saying "place the order"."""
    with Session.begin() as s:
        if chat := s.get(Chat, user.id, with_for_update=True):
            chat.messages = [*chat.messages, *({"role": "assistant", "content": x} for x in texts)]
            if chat.pending:
                chat.pending = {**chat.pending, "typed_yes": False}
