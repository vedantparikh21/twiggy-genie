"""Creating users and editing profiles."""
import math
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator

from . import config
from .catalog import catalog
from .db import Cart, Session, User
from .guard import normalise_diet, read_allergens

_CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi", "madras": "Chennai"}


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


def _fields(profile: Profile) -> dict:
    data = profile.model_dump()
    tracked, untracked = read_allergens(data["allergens"])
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


def update_profile(user_id: int, profile: Profile) -> User:
    with Session.begin() as s:
        user = s.get(User, user_id)
        for key, value in _fields(profile).items():
            setattr(user, key, value)
    return user
