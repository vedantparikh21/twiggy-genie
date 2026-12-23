"""The typed shapes shared by the REST API and the MCP tools."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class DishOut(BaseModel):
    dish_id: str
    name: str
    price: int
    veg_type: str
    spice_level: int
    allergens: list[str]
    rating: float
    eta_minutes: int


class RestaurantHit(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    rating: float
    open_now: bool
    dishes: list[DishOut]


class Relaxation(BaseModel):
    """The smallest change to a soft limit that would give results."""
    change: str
    matches: int
    example: str


class AppliedRules(BaseModel):
    diet: str
    excluded_allergens: list[str]


class SearchOut(BaseModel):
    results: list[RestaurantHit]
    applied_rules: AppliedRules
    notes: list[str]
    nearest: list[Relaxation]


class BlockedDish(BaseModel):
    dish_id: str
    name: str
    reason: str


class MenuOut(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    open_now: bool
    applied_rules: AppliedRules
    dishes: list[DishOut]
    blocked: list[BlockedDish]


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    spice_level: int
    allergens: list[str]


class CartOut(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    lines: list[CartLine]
    total: int
    eta_minutes: int | None
    applied_rules: AppliedRules


class Check(BaseModel):
    rule: str
    passed: bool
    detail: str


class PreviewOut(BaseModel):
    status: Literal["ready", "needs_approval", "blocked"]
    confirmation_id: str | None
    expires_in_seconds: int | None
    cart: CartOut
    checks: list[Check]
    delivery_address: str
    next_step: str


class OrderOut(BaseModel):
    order_id: str
    status: Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]
    restaurant_name: str
    lines: list[CartLine]
    total: int
    eta_minutes: int
    delivery_address: str
    placed_at: datetime
