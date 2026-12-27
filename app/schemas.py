"""The typed shapes shared by the REST API and the MCP tools."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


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
    """The wish contract: profile rules plus what the user said about this order."""
    diet: str
    excluded_allergens: list[str]
    unverifiable_allergens: list[str] = []
    for_friend: bool = Field(False, description="The user said on the website that this one order is for a friend: their own diet only warns, allergies still block.")
    max_total: int | None = None
    max_eta_minutes: int | None = None


class SearchOut(BaseModel):
    city: str = Field(description="The user's city now. Everything here is in this city; it may differ from earlier in the chat.")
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
    city: str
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
    friend: str | None = Field(None, description="In a group order: whose dish this is, e.g. 'Friend 1'. Empty for the user's own.")

    @classmethod
    def of(cls, dish, quantity: int, friend: str | None = None) -> "CartLine":
        return cls(dish_id=dish.id, name=dish.name, quantity=quantity, unit_price=dish.price, line_total=dish.price * quantity,
                   spice_level=dish.spice_level, allergens=dish.allergens, friend=friend)


class CartOut(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    lines: list[CartLine]
    friends: list[CartLine] = Field([], description="Dishes that friends added from the user's shared link. Only they, or the user on the website, can change these.")
    total: int = Field(description="In rupees, the friends' dishes included")
    eta_minutes: int | None
    applied_rules: AppliedRules


class Check(BaseModel):
    """One line of the receipt. A failed `hard` line blocks the order, `approval`
    needs the user's explicit OK, `warning` is only shown."""
    rule: str
    passed: bool
    detail: str
    severity: Literal["hard", "approval", "warning"] = "hard"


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
