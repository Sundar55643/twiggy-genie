"""Evaluator-facing API routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_db_session
from app.schemas.eval import EvaluatorTokenRequest, EvaluatorTokenResponse
from app.services.evaluator import issue_evaluator_token

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.post("/token", response_model=EvaluatorTokenResponse)
def create_evaluator_token(
    profile: EvaluatorTokenRequest,
    session: Annotated[Session, Depends(get_db_session)],
) -> EvaluatorTokenResponse:
    """Create a fresh evaluator profile and return its bearer token once."""
    try:
        token = issue_evaluator_token(session, profile)
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Evaluator token creation failed. Please retry.",
        ) from None
    return EvaluatorTokenResponse(token=token)
