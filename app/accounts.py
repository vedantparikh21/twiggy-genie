"""Creating users and editing profiles."""
from pydantic import BaseModel, Field, field_validator

from . import config
from .catalog import catalog
from .db import Session, User
from .guard import normalise_allergens, normalise_diet

_CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi", "madras": "Chennai"}


class Profile(BaseModel):
    diet: str = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int = Field(default=config.DEFAULT_BUDGET, ge=1, le=100_000)
    name: str = Field(default="", max_length=80)
    address: str = Field(default="", max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("diet")
    @classmethod
    def _diet(cls, value):
        return normalise_diet(value)

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, value):
        return sorted(normalise_allergens(value))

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
    centre = catalog().city_centres[profile.city]
    if data["lat"] is None or data["lng"] is None:
        data["lat"], data["lng"] = centre
    return data


def create_user(profile: Profile, email=None, password_hash=None, is_eval=False) -> User:
    with Session.begin() as s:
        user = User(email=email, password_hash=password_hash, is_eval=is_eval, **_fields(profile))
        s.add(user)
    return user


def update_profile(user_id: int, profile: Profile) -> User:
    with Session.begin() as s:
        user = s.get(User, user_id)
        for key, value in _fields(profile).items():
            setattr(user, key, value)
    return user
