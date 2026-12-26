"""Tests for the FastAPI foundation and safe database configuration."""

from __future__ import annotations

import asyncio
import logging
import os
from unittest.mock import Mock

import httpx
import pytest

from app import config
from app.config import DatabaseConfigurationError, validate_database_url
from app.main import create_app

VALID_URL = (
    "postgresql://unit:test-only@db.example.invalid:5432/twiggy"
    "?sslmode=verify-full&channel_binding=require"
)


@pytest.fixture(autouse=True)
def isolate_dotenv_path(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(config, "ROOT_ENV_PATH", tmp_path / "not-present.env")


@pytest.mark.asyncio
async def test_health_route_works_in_process_without_database_connection(monkeypatch) -> None:
    engine_factory = Mock(side_effect=AssertionError("Database engine must stay unused"))
    monkeypatch.setattr("app.db.create_engine", engine_factory)
    application = create_app(database_url=VALID_URL)

    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await asyncio.wait_for(client.get("/health"), timeout=5)

    assert application.title == "Twiggy Genie API"
    assert application.version == "0.1.0"
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    engine_factory.assert_not_called()


@pytest.mark.asyncio
async def test_lifespan_creates_engine_without_connecting_and_disposes(
    monkeypatch,
) -> None:
    monkeypatch.delenv("PGSSLMODE", raising=False)
    monkeypatch.delenv("PGCHANNELBINDING", raising=False)
    engine = Mock()
    engine_factory = Mock(return_value=engine)
    monkeypatch.setattr("app.db.create_engine", engine_factory)
    application = create_app(database_url=VALID_URL)

    engine_factory.assert_not_called()
    async with application.router.lifespan_context(application):
        engine_factory.assert_called_once()
        engine.connect.assert_not_called()
        engine.raw_connection.assert_not_called()
        assert application.state.session_factory is not None

    engine.dispose.assert_called_once_with()
    engine.connect.assert_not_called()
    engine.raw_connection.assert_not_called()


def test_database_url_requires_explicit_allowed_tls(monkeypatch) -> None:
    monkeypatch.delenv("PGSSLMODE", raising=False)
    monkeypatch.delenv("PGCHANNELBINDING", raising=False)

    parsed = validate_database_url(VALID_URL)

    assert parsed.drivername == "postgresql+psycopg"
    assert parsed.query == {"sslmode": "verify-full", "channel_binding": "require"}
    assert "test-only" not in parsed.render_as_string()


def test_database_url_rejects_missing_or_weak_sslmode(monkeypatch) -> None:
    monkeypatch.delenv("PGSSLMODE", raising=False)
    monkeypatch.delenv("PGCHANNELBINDING", raising=False)
    url_without_sslmode = "postgresql://unit:secret@db.invalid/twiggy"
    url_with_weak_sslmode = f"{url_without_sslmode}?sslmode=prefer"

    for url in (url_without_sslmode, url_with_weak_sslmode):
        with pytest.raises(DatabaseConfigurationError) as error:
            validate_database_url(url)
        assert "secret" not in str(error.value)


def test_database_url_rejects_tls_environment_overrides(monkeypatch) -> None:
    monkeypatch.setenv("PGSSLMODE", "disable")
    monkeypatch.delenv("PGCHANNELBINDING", raising=False)

    with pytest.raises(DatabaseConfigurationError) as error:
        validate_database_url(VALID_URL)
    assert "unit" not in str(error.value)


def test_root_dotenv_loads_values_when_process_environment_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    env_file = tmp_path / ".env"
    secret_value = "postgresql://dotenv-user:dotenv-secret@db.example.invalid/twiggy?sslmode=require"
    env_file.write_text(f"DATABASE_URL={secret_value}\n", encoding="utf-8")
    monkeypatch.setattr(config, "ROOT_ENV_PATH", env_file)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    try:
        with caplog.at_level(logging.DEBUG):
            assert config.get_database_url_from_environment() == secret_value
        assert secret_value not in caplog.text
        assert "dotenv-secret" not in caplog.text
    finally:
        os.environ.pop("DATABASE_URL", None)


def test_process_environment_takes_precedence_over_dotenv(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=postgresql://dotenv-value/db\n", encoding="utf-8")
    monkeypatch.setattr(config, "ROOT_ENV_PATH", env_file)
    monkeypatch.setenv("DATABASE_URL", "postgresql://process-value/db")

    assert config.get_database_url_from_environment() == "postgresql://process-value/db"


def test_missing_dotenv_does_not_raise_or_clear_process_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(config, "ROOT_ENV_PATH", tmp_path / "missing.env")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert config.get_database_url_from_environment() is None
    assert config.get_database_url_from_environment() is None
