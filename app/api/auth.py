"""Registration and login REST endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_db_session
from app.schemas.accounts import LoginRequest, SignupRequest, TokenResponse
from app.services.accounts import (
    EmailAlreadyRegisteredError,
    InvalidCredentialsError,
    login_user,
    register_user,
)

router = APIRouter(prefix="/api/auth", tags=["authentication"])


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def signup(
    signup_request: SignupRequest,
    session: Annotated[Session, Depends(get_db_session)],
) -> TokenResponse:
    try:
        return TokenResponse(token=register_user(session, signup_request))
    except EmailAlreadyRegisteredError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account registration is temporarily unavailable. Please retry.",
        ) from None


@router.post("/login", response_model=TokenResponse)
def login(
    login_request: LoginRequest,
    session: Annotated[Session, Depends(get_db_session)],
) -> TokenResponse:
    try:
        return TokenResponse(
            token=login_user(
                session,
                email=login_request.email,
                password=login_request.password,
            )
        )
    except InvalidCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Login is temporarily unavailable. Please retry.",
        ) from None
