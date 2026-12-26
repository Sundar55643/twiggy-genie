"""FastAPI application factory for Twiggy Genie."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from mcp.server.mcpserver import MCPServer
from sqlalchemy.orm import Session, sessionmaker

from app.api.eval import router as evaluation_router
from app.config import get_database_url_from_environment
from app.db import create_session_factory
from app.mcp_server.server import create_mcp_asgi_app


def create_app(
    *,
    database_url: str | None = None,
    session_factory: sessionmaker[Session] | None = None,
    mcp_server: MCPServer | None = None,
) -> FastAPI:
    """Build the app; tests can inject a session factory without a database."""
    resolved_url = database_url if database_url is not None else get_database_url_from_environment()
    mcp_asgi_app = None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = None
        app.state.session_factory = session_factory
        if session_factory is None and resolved_url:
            engine, app.state.session_factory = create_session_factory(resolved_url)
        try:
            if mcp_asgi_app is None:
                raise RuntimeError("MCP transport was not initialized")
            async with mcp_asgi_app.router.lifespan_context(mcp_asgi_app):
                yield
        finally:
            if engine is not None:
                engine.dispose()

    application = FastAPI(
        title="Twiggy Genie API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.include_router(evaluation_router)
    mcp_asgi_app = create_mcp_asgi_app(
        lambda: getattr(application.state, "session_factory", None),
        server=mcp_server,
    )
    @application.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    # Mount last so existing API routes retain precedence. The SDK owns the
    # exact /mcp route internally; mounting it at /mcp would produce /mcp/mcp.
    application.mount("/", mcp_asgi_app)

    return application


app = create_app()
