"""Parameterized persistence operations for registered accounts and profiles."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

_INSERT_USER = text(
    """
    INSERT INTO users (email, password_hash, diet, allergens, city, budget)
    VALUES (:email, :password_hash, :diet, :allergens, :city, :budget)
    RETURNING id
    """
).bindparams(bindparam("allergens", type_=ARRAY(Text())))

_INSERT_TOKEN = text(
    """
    INSERT INTO api_tokens (token_hash, user_id)
    VALUES (:token_hash, :user_id)
    """
)

_FIND_CREDENTIALS = text(
    """
    SELECT id, password_hash
    FROM users
    WHERE email = :email
    """
)

_GET_PROFILE = text(
    """
    SELECT diet, allergens, city, budget, address
    FROM users
    WHERE id = :user_id
    """
)

_UPDATE_PROFILE = text(
    """
    UPDATE users
    SET diet = :diet,
        allergens = :allergens,
        city = :city,
        budget = :budget,
        address = :address
    WHERE id = :user_id
    RETURNING diet, allergens, city, budget, address
    """
).bindparams(bindparam("allergens", type_=ARRAY(Text())))


def create_registered_user(
    session: Session,
    *,
    email: str,
    password_hash: str,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int,
    token_hash: str,
) -> int:
    """Insert a registered user and its initial token atomically."""
    with session.begin():
        user_id = session.execute(
            _INSERT_USER,
            {
                "email": email,
                "password_hash": password_hash,
                "diet": diet,
                "allergens": allergens,
                "city": city,
                "budget": budget,
            },
        ).scalar_one()
        session.execute(
            _INSERT_TOKEN,
            {"token_hash": token_hash, "user_id": user_id},
        )
    return int(user_id)


def get_credentials(session: Session, *, email: str) -> Mapping[str, Any] | None:
    return (
        session.execute(_FIND_CREDENTIALS, {"email": email})
        .mappings()
        .one_or_none()
    )


def insert_api_token(session: Session, *, user_id: int, token_hash: str) -> None:
    session.execute(
        _INSERT_TOKEN,
        {"token_hash": token_hash, "user_id": user_id},
    )


def get_profile(session: Session, *, user_id: int) -> Mapping[str, Any] | None:
    return (
        session.execute(_GET_PROFILE, {"user_id": user_id})
        .mappings()
        .one_or_none()
    )


def update_profile(
    session: Session,
    *,
    user_id: int,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int,
    address: str | None,
) -> Mapping[str, Any] | None:
    with session.begin():
        return (
            session.execute(
                _UPDATE_PROFILE,
                {
                    "user_id": user_id,
                    "diet": diet,
                    "allergens": allergens,
                    "city": city,
                    "budget": budget,
                    "address": address,
                },
            )
            .mappings()
            .one_or_none()
        )
