"""Evaluator token issuance service."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.repositories.eval_users import persist_evaluator_user_and_token
from app.schemas.eval import EvaluatorTokenRequest
from app.security.tokens import generate_bearer_token, hash_bearer_token


def issue_evaluator_token(session: Session, profile: EvaluatorTokenRequest) -> str:
    """Create a fresh evaluator identity and return its plaintext token once."""
    token = generate_bearer_token()
    token_hash = hash_bearer_token(token)
    persist_evaluator_user_and_token(
        session,
        diet=profile.diet,
        allergens=profile.allergens,
        city=profile.city,
        budget=profile.budget,
        token_hash=token_hash,
    )
    return token
