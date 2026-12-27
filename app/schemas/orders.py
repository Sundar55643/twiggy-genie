"""Typed contracts for order preview and placement."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
)


class PreviewOrderInput(BaseModel):
    """Internal empty input contract for preview_order."""

    model_config = ConfigDict(extra="forbid")


class PlaceOrderInput(BaseModel):
    """The sole public argument accepted by place_order."""

    model_config = ConfigDict(extra="forbid")

    confirmation_id: StrictStr = Field(min_length=36, max_length=36)

    @field_validator("confirmation_id")
    @classmethod
    def validate_confirmation_id(cls, value: str) -> str:
        from uuid import UUID

        try:
            UUID(value)
        except ValueError:
            raise ValueError("confirmation_id must be a UUID") from None
        return value


class RestPlaceOrderInput(PlaceOrderInput):
    """REST placement requires a separate explicit user approval signal."""

    user_confirmed: StrictBool


class PreviewItem(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int


class AllergenSafetyCheck(BaseModel):
    passed: bool
    names: list[str]


class DietSafetyCheck(BaseModel):
    passed: bool
    profile: str


class BudgetSafetyCheck(BaseModel):
    within: bool
    budget: int


class RestaurantOpenSafetyCheck(BaseModel):
    passed: bool


class SafetyReceipt(BaseModel):
    allergens: AllergenSafetyCheck
    diet: DietSafetyCheck
    budget: BudgetSafetyCheck
    restaurant_open: RestaurantOpenSafetyCheck


class OrderPreview(BaseModel):
    confirmation_id: str
    step: Literal[1, 2]
    items: list[PreviewItem]
    total: int
    eta_minutes: int
    expires_at: datetime
    safety_receipt: SafetyReceipt


class PlacedOrderResult(BaseModel):
    status: Literal["placed"]
    order_id: int
    eta_minutes: int


class SecondConfirmationRequiredResult(BaseModel):
    status: Literal["second_confirmation_required"]
    preview: OrderPreview


PlaceOrderOutput = Annotated[
    PlacedOrderResult | SecondConfirmationRequiredResult,
    Field(discriminator="status"),
]


class TrackOrderInput(BaseModel):
    """The sole public argument accepted by track_order."""

    model_config = ConfigDict(extra="forbid")

    order_id: StrictInt = Field(gt=0)


class CancelOrderInput(BaseModel):
    """The sole public argument accepted by cancel_order."""

    model_config = ConfigDict(extra="forbid")

    order_id: StrictInt = Field(gt=0)


class TrackOrderOutput(BaseModel):
    order_id: int
    status: Literal[
        "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
    ]
    total: int
    eta_minutes: int
    placed_at: datetime


class CancelOrderOutput(BaseModel):
    order_id: int
    status: Literal["CANCELLED"]
