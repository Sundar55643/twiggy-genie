"""Evaluator API request and response models."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

from app.domain.normalization import (
    NormalizationError,
    normalize_allergens,
    normalize_diet,
)


class EvaluatorTokenRequest(BaseModel):
    """Exact profile fields accepted by POST /api/eval/token."""

    model_config = ConfigDict(extra="forbid")

    diet: StrictStr
    allergens: list[StrictStr] = Field(max_length=32)
    city: StrictStr = Field(max_length=128)
    budget: StrictInt = Field(ge=0, le=2_147_483_647)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, value: str) -> str:
        try:
            return normalize_diet(value)
        except NormalizationError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, values: list[str]) -> list[str]:
        try:
            return normalize_allergens(values)
        except NormalizationError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str) -> str:
        city = value.strip()
        if "\x00" in city:
            raise ValueError("city cannot contain a null character")
        return city


class EvaluatorTokenResponse(BaseModel):
    """The evaluator receives the plaintext token exactly once."""

    token: StrictStr
