"""The catalogue is read-only, so it is loaded once and searched in memory.
That keeps search fast even when the free database is far from the server."""
from collections import defaultdict
from functools import lru_cache

from sqlalchemy import select

from .db import Dish, Restaurant, Session


class Catalog:
    def __init__(self, restaurants: list[Restaurant], dishes: list[Dish]):
        self.restaurants = {r.id: r for r in restaurants}
        self.dishes = {d.id: d for d in dishes}
        self.menus: dict[str, list[Dish]] = defaultdict(list)
        for d in sorted(dishes, key=lambda d: d.id):
            self.menus[d.restaurant_id].append(d)
        # No addresses in the dataset: a new user starts at the middle of their city.
        points = defaultdict(list)
        for r in restaurants:
            points[r.city].append((r.lat, r.lng))
        self.city_centres = {
            city: (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps))
            for city, ps in points.items()
        }


@lru_cache(maxsize=1)
def catalog() -> Catalog:
    with Session() as s:
        return Catalog(list(s.scalars(select(Restaurant))), list(s.scalars(select(Dish))))
