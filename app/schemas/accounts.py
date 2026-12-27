"""Request and response models for registered users and profiles."""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

from app.domain.normalization import (
    NormalizationError,
    normalize_allergens,
    normalize_diet,
)

_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 320 or not _EMAIL_RE.fullmatch(email):
        raise ValueError("email must be a valid email address")
    return email


def _normalize_city(value: str) -> str:
    city = value.strip()
    if len(city) > 128 or "\x00" in city:
        raise ValueError("city must be at most 128 characters and cannot contain a null character")
    return city


def _normalize_diet(value: str) -> str:
    try:
        return normalize_diet(value)
    except NormalizationError as exc:
        raise ValueError(str(exc)) from None


def _normalize_allergens(values: list[str]) -> list[str]:
    try:
        return normalize_allergens(values)
    except NormalizationError as exc:
        raise ValueError(str(exc)) from None


class SignupRequest(BaseModel):
    """Exact fields required to register an account and its initial profile."""

    model_config = ConfigDict(extra="forbid")

    email: StrictStr
    password: StrictStr = Field(min_length=8, max_length=1024)
    diet: StrictStr
    allergens: list[StrictStr] = Field(max_length=32)
    city: StrictStr
    budget: Annotated[StrictInt, Field(ge=0, le=2_147_483_647)]

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, value: str) -> str:
        return _normalize_diet(value)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, values: list[str]) -> list[str]:
        return _normalize_allergens(values)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        return _normalize_city(value)


class LoginRequest(BaseModel):
    """Credentials accepted by the login endpoint."""

    model_config = ConfigDict(extra="forbid")

    email: StrictStr
    password: StrictStr = Field(min_length=1, max_length=1024)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class TokenResponse(BaseModel):
    token: StrictStr


class ProfileUpdateRequest(BaseModel):
    """Complete profile update; address is managed only through this route."""

    model_config = ConfigDict(extra="forbid")

    diet: StrictStr
    allergens: list[StrictStr] = Field(max_length=32)
    city: StrictStr
    budget: Annotated[StrictInt, Field(ge=0, le=2_147_483_647)]
    address: StrictStr | None = Field(max_length=500)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, value: str) -> str:
        return _normalize_diet(value)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, values: list[str]) -> list[str]:
        return _normalize_allergens(values)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        return _normalize_city(value)

    @field_validator("address")
    @classmethod
    def validate_address(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("address cannot contain a null character")
        return value.strip() if value is not None else None


class ProfileResponse(BaseModel):
    diet: str
    allergens: list[str]
    city: str
    budget: int
    address: str | None
