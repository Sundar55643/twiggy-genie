"""Synchronous SQLAlchemy engine and request-scoped session dependency."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import HTTPException, Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import validate_database_url


def create_session_factory(database_url: str) -> tuple[Engine, sessionmaker[Session]]:
    """Create an engine and session factory without connecting eagerly."""
    url = validate_database_url(database_url)
    engine = create_engine(url, pool_pre_ping=True)
    return engine, sessionmaker(engine, expire_on_commit=False)


def get_db_session(request: Request) -> Iterator[Session]:
    """Yield one request-scoped database session or fail closed if unconfigured."""
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database service is unavailable.")

    with session_factory() as session:
        yield session
