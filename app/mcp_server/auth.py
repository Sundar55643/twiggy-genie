"""Per-request authentication for custom Twiggy Genie bearer tokens."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from mcp.server.auth.provider import AccessToken
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.security.tokens import hash_bearer_token

SessionFactoryProvider = Callable[[], sessionmaker[Session] | None]

_LOOKUP_ACTIVE_TOKEN = text(
    """
    SELECT users.id
    FROM api_tokens
    JOIN users ON users.id = api_tokens.user_id
    WHERE api_tokens.token_hash = :token_hash
      AND api_tokens.revoked_at IS NULL
    """
)


class DatabaseTokenVerifier:
    """Verify one opaque bearer token against the local token and user tables."""

    def __init__(self, session_factory_provider: SessionFactoryProvider) -> None:
        self._session_factory_provider = session_factory_provider

    async def verify_token(self, token: str) -> AccessToken | None:
        """Return a request identity for a valid token, failing closed on errors."""
        token_hash = hash_bearer_token(token)
        try:
            user_id = await asyncio.to_thread(self._lookup_user_id, token_hash)
        except (SQLAlchemyError, RuntimeError):
            # Do not expose or log database details, token values, or token hashes.
            return None

        if user_id is None:
            return None
        return AccessToken(
            token=token,
            client_id="twiggy-genie",
            scopes=[],
            subject=str(user_id),
        )

    def _lookup_user_id(self, token_hash: str) -> int | None:
        session_factory = self._session_factory_provider()
        if session_factory is None:
            raise RuntimeError("Database session factory is unavailable")
        with session_factory() as session:
            value = session.execute(
                _LOOKUP_ACTIVE_TOKEN,
                {"token_hash": token_hash},
            ).scalar_one_or_none()
        return int(value) if value is not None else None
