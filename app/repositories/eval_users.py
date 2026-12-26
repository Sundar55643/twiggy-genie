"""Transactional persistence for evaluator users and their API tokens."""

from __future__ import annotations

from sqlalchemy import Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

_INSERT_EVALUATOR_USER = text(
    """
    INSERT INTO users (email, password_hash, diet, allergens, city, budget)
    VALUES (NULL, NULL, :diet, :allergens, :city, :budget)
    RETURNING id
    """
).bindparams(bindparam("allergens", type_=ARRAY(Text())))

_INSERT_API_TOKEN = text(
    """
    INSERT INTO api_tokens (token_hash, user_id)
    VALUES (:token_hash, :user_id)
    """
)


def persist_evaluator_user_and_token(
    session: Session,
    *,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int,
    token_hash: str,
) -> int:
    """Insert the user and token digest atomically, returning the generated user ID."""
    user_parameters: dict[str, object] = {
        "diet": diet,
        "allergens": allergens,
        "city": city,
        "budget": budget,
    }

    with session.begin():
        user_id = session.execute(_INSERT_EVALUATOR_USER, user_parameters).scalar_one()
        session.execute(
            _INSERT_API_TOKEN,
            {"token_hash": token_hash, "user_id": user_id},
        )

    return user_id
