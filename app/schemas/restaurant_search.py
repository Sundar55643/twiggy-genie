"""Typed MCP input and output models for restaurant discovery."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator


class SearchRestaurantsInput(BaseModel):
    """The optional dish-name filter accepted by search_restaurants."""

    model_config = ConfigDict(extra="forbid")

    dish_name: StrictStr | None = Field(default=None, max_length=100)

    @field_validator("dish_name", mode="before")
    @classmethod
    def normalize_dish_name(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed or None
        return value


class SearchDishResult(BaseModel):
    dish_id: str
    name: str
    base_name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    allergens: list[str]
    price: int
    rating: float
    spice_level: int
    prep_minutes: int


class GetMenuInput(BaseModel):
    """The restaurant identifier accepted by get_menu."""

    model_config = ConfigDict(extra="forbid")

    restaurant_id: StrictStr = Field(min_length=1, max_length=100)

    @field_validator("restaurant_id", mode="before")
    @classmethod
    def trim_restaurant_id(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class GetMenuRestaurantSummary(BaseModel):
    """Restaurant fields safe to expose with a menu."""

    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool


class GetMenuOutput(BaseModel):
    """Profile-filtered menu and a safe explanation of the result."""

    reason: Literal[
        "menu_found",
        "restaurant_not_found",
        "menu_empty",
        "no_eligible_dishes",
    ]
    message: str
    restaurant: GetMenuRestaurantSummary | None
    dishes: list[SearchDishResult]
    constraints: list[str] = Field(default_factory=list)


class AddToCartInput(BaseModel):
    """Exact quantity-setting request accepted by add_to_cart."""

    model_config = ConfigDict(extra="forbid")

    dish_id: StrictStr = Field(min_length=1, max_length=100)
    quantity: StrictInt

    @field_validator("dish_id", mode="before")
    @classmethod
    def trim_dish_id(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class CartLineResult(BaseModel):
    dish_id: str
    name: str
    base_name: str
    quantity: int
    unit_price: int
    current_price: int
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    allergens: list[str]


class CartSummary(BaseModel):
    restaurant_id: str | None
    items: list[CartLineResult]
    total: int | None


class ViewCartLineResult(CartLineResult):
    """Current cart line, including defensive missing-dish and eligibility state."""

    name: str | None
    base_name: str | None
    current_price: int | None
    veg_type: Literal["veg", "egg", "nonveg"] | None
    jain_friendly: bool | None
    allergens: list[str] | None
    eligible: bool
    exclusion_reasons: list[str] = Field(default_factory=list)
    price_changed: bool | None


class ViewCartSummary(CartSummary):
    """Safe restaurant details and totals for the authenticated user's cart."""

    restaurant: GetMenuRestaurantSummary | None
    items: list[ViewCartLineResult]
    item_count: int
    snapshot_total: int
    is_orderable: bool


class ViewCartOutput(BaseModel):
    message: str
    cart: ViewCartSummary | None
    constraints: list[str] = Field(default_factory=list)


class SearchRestaurantResult(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    matching_dishes: list[SearchDishResult] = Field(default_factory=list)


class AddToCartOutput(BaseModel):
    outcome: Literal["item_set", "item_removed", "item_already_absent", "rejected"]
    message: str
    cart: CartSummary | None
    alternatives: list[SearchRestaurantResult] = Field(default_factory=list, max_length=3)
    constraints: list[str] = Field(default_factory=list)


class SearchRestaurantsOutput(BaseModel):
    """Safe structured results and, when needed, safe alternatives."""

    reason: Literal[
        "results_found",
        "no_restaurants",
        "no_restaurants_in_city",
        "no_matching_dish",
        "excluded_by_diet",
        "excluded_by_allergens",
        "excluded_by_diet_and_allergens",
    ]
    message: str
    restaurants: list[SearchRestaurantResult]
    alternatives: list[SearchRestaurantResult] = Field(default_factory=list, max_length=3)
    constraints: list[str] = Field(default_factory=list)
