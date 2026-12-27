"""Shared REST authentication dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.mcp_server.auth import DatabaseTokenVerifier

_bearer_scheme = HTTPBearer(auto_error=False)


async def authenticated_user_id(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)
    ],
) -> int:
    """Resolve the request identity only from a valid bearer token."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer authentication is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    verifier = DatabaseTokenVerifier(
        lambda: getattr(request.app.state, "session_factory", None)
    )
    access_token = await verifier.verify_token(credentials.credentials)
    if access_token is None or access_token.subject is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        user_id = int(access_token.subject)
    except ValueError:
        user_id = 0
    if user_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token identity is invalid.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user_id
