"""Creating users and editing profiles."""
import math
import re

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import auth, config
from .catalog import catalog
from .db import Cart, Session, User
from . import wish
from .guard import normalise_diet, read_allergens, says_ill, stricter_diet, tastes_in

_CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi", "madras": "Chennai"}


def cities_in(text: str) -> set[str]:
    """Our cities that an address names."""
    names = {c.lower(): c for c in catalog().city_centres} | _CITY_ALIASES
    return {city for name, city in names.items() if re.search(rf"\b{name}\b", text.lower())}


# Text a database can store: no NUL bytes, no broken unicode. Length caps keep one user from slowing the rest.
_CLEAN = r"^[^\x00]*$"
Word = Annotated[str, StringConstraints(max_length=200, pattern=_CLEAN)]
Allergens = Annotated[list[Word], Field(max_length=20)]


class Profile(BaseModel):
    diet: str = "nonveg"
    allergens: Allergens = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int = Field(default=config.DEFAULT_BUDGET, ge=1, le=100_000)
    name: str = Field(default="", max_length=80, pattern=_CLEAN)
    taste: str = Field(default="", max_length=200, pattern=_CLEAN)  # "not too spicy": a wish, not a safety rule
    address: str = Field(default="", max_length=300, pattern=_CLEAN)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("diet")
    @classmethod
    def _diet(cls, value):
        return normalise_diet(value)

    @field_validator("allergens", mode="before")
    @classmethod
    def _no_allergens(cls, value):
        return [] if value is None else value

    @field_validator("budget", mode="before")
    @classmethod
    def _whole_rupees(cls, value):
        if value is None:
            return config.DEFAULT_BUDGET
        return int(value) if isinstance(value, float) and math.isfinite(value) else value

    @field_validator("city")
    @classmethod
    def _city(cls, value):
        key = value.strip().lower()
        for city in catalog().city_centres:
            if city.lower() == key or city == _CITY_ALIASES.get(key):
                return city
        raise ValueError(f"We deliver only in {', '.join(sorted(catalog().city_centres))}.")


def _fields(profile: Profile, saved=()) -> dict:
    """`saved`: untracked allergies already on file. The form sends them back, and they must not be read a second time."""
    data = profile.model_dump()
    if (others := cities_in(profile.address)) and profile.city not in others:
        raise ValueError(f"That address is in {' and '.join(sorted(others))}, but your city is {profile.city}. "
                         f"Change one of them, or add \"{profile.city}\" to the address.")
    kept = {a for a in data["allergens"] if a in saved}
    entries = [a for a in data["allergens"] if a not in saved]
    # People mix up the two boxes. An allergy in the taste box is an allergy, and the other way round.
    in_taste = wish.read(data["taste"])
    ill = [part for part in re.split(r"[,;.\n]|\b(?:but|lekin|par)\b", data["taste"], flags=re.I) if says_ill(part)]
    tracked, untracked = read_allergens([*entries, *in_taste.allergens, *ill])
    untracked |= kept
    data["diet"] = stricter_diet(data["diet"], in_taste.diet)
    moved = [taste for taste in tastes_in(entries) if taste not in data["taste"]]
    data["taste"] = ", ".join([*filter(None, [data["taste"].strip()]), *moved])[:200]
    data["allergens"], data["untracked_allergens"] = sorted(tracked), sorted(untracked)
    centre = catalog().city_centres[profile.city]
    if data["lat"] is None or data["lng"] is None:
        data["lat"], data["lng"] = centre
    return data


def create_user(profile: Profile, email=None, password_hash=None, is_eval=False) -> User:
    with Session.begin() as s:
        user = User(email=email, password_hash=password_hash, is_eval=is_eval, **_fields(profile))
        s.add(user)
        s.flush()
        s.add(Cart(user_id=user.id, items={}, rules={}))
    return user


def make_demo_logins() -> None:
    """The test logins of the README, made once. A profile that somebody changed later is left as it is."""
    for email, profile in config.DEMO_LOGINS.items():
        with Session() as s:
            if s.scalar(select(User.id).where(User.email == email)):
                continue
        try:
            create_user(Profile(**profile), email=email, password_hash=auth.hash_password(config.DEMO_PASSWORD), is_eval=True)
        except IntegrityError:  # a second instance was faster
            pass


def update_profile(user_id: int, profile: Profile) -> User:
    with Session.begin() as s:
        user = s.get(User, user_id)
        if profile.city != user.city:  # the old street, sent back by the form, is not in the new city
            stale = {"address": ""} if profile.address.strip() == user.address.strip() else {}
            stale |= {"lat": None, "lng": None} if (profile.lat, profile.lng) == (user.lat, user.lng) else {}
            profile = profile.model_copy(update=stale)
        for key, value in _fields(profile, user.untracked_allergens or ()).items():
            setattr(user, key, value)
    return user
