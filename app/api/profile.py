"""Authenticated profile retrieval and update endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import authenticated_user_id
from app.db import get_db_session
from app.schemas.accounts import ProfileResponse, ProfileUpdateRequest
from app.services.accounts import (
    ProfileNotFoundError,
    get_user_profile,
    update_user_profile,
)

router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get("", response_model=ProfileResponse)
def get_profile(
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> ProfileResponse:
    try:
        return get_user_profile(session, user_id=user_id)
    except ProfileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Profile lookup is temporarily unavailable. Please retry.",
        ) from None


@router.put("", response_model=ProfileResponse)
def put_profile(
    profile: ProfileUpdateRequest,
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> ProfileResponse:
    try:
        return update_user_profile(session, user_id=user_id, profile=profile)
    except ProfileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Profile update is temporarily unavailable. Please retry.",
        ) from None
