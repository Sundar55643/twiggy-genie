"""Typed MCP input and output models for restaurant discovery."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator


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


class SearchRestaurantResult(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    matching_dishes: list[SearchDishResult] = Field(default_factory=list)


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
