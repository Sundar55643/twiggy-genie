"""Environment-backed application configuration.

Local development loads the project-root ``.env`` file with ``override=False``.
Existing operating-system environment variables therefore take precedence, as do
Vercel-provided variables in deployment. A missing ``.env`` file is tolerated.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url

ALLOWED_DATABASE_QUERY_PARAMS: dict[str, frozenset[str]] = {
    "sslmode": frozenset({"require", "verify-ca", "verify-full"}),
    "channel_binding": frozenset({"require"}),
}
PROTECTED_POSTGRES_ENV_KEYS = ("PGSSLMODE", "PGCHANNELBINDING")
ROOT_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def _load_root_dotenv() -> None:
    """Load root-local environment defaults without overriding process values."""
    load_dotenv(dotenv_path=ROOT_ENV_PATH, override=False)


class DatabaseConfigurationError(ValueError):
    """Raised when database settings do not meet the application's TLS policy."""


def get_database_url_from_environment() -> str | None:
    """Load local defaults, then read DATABASE_URL without exposing its value."""
    _load_root_dotenv()
    value = os.environ.get("DATABASE_URL", "").strip()
    return value or None


def validate_database_url(raw_url: str) -> URL:
    """Validate and normalize a PostgreSQL URL without opening a connection.

    The returned SQLAlchemy URL is safe to pass directly to
    ``create_engine``. Error messages intentionally omit the input URL.
    """
    _load_root_dotenv()
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise DatabaseConfigurationError("DATABASE_URL is required.")

    if any(os.environ.get(key, "").strip() for key in PROTECTED_POSTGRES_ENV_KEYS):
        raise DatabaseConfigurationError(
            "PostgreSQL TLS environment overrides must be unset."
        )

    normalized = raw_url.strip()
    if normalized.startswith("postgres://"):
        normalized = "postgresql+psycopg://" + normalized[len("postgres://") :]
    elif normalized.startswith("postgresql://"):
        normalized = "postgresql+psycopg://" + normalized[len("postgresql://") :]

    try:
        parsed = make_url(normalized)
    except Exception as exc:
        raise DatabaseConfigurationError("DATABASE_URL is invalid.") from exc

    if parsed.drivername != "postgresql+psycopg":
        raise DatabaseConfigurationError("DATABASE_URL must use PostgreSQL with Psycopg.")

    if urlsplit(normalized).fragment:
        raise DatabaseConfigurationError("DATABASE_URL fragments are not allowed.")

    query = parsed.query
    if "sslmode" not in query:
        raise DatabaseConfigurationError("DATABASE_URL must explicitly set sslmode.")

    for key, value in query.items():
        if key not in ALLOWED_DATABASE_QUERY_PARAMS:
            raise DatabaseConfigurationError("DATABASE_URL has an unsupported query parameter.")
        allowed_values = ALLOWED_DATABASE_QUERY_PARAMS[key]
        if isinstance(value, (tuple, list)) or value not in allowed_values:
            raise DatabaseConfigurationError("DATABASE_URL has an unsupported TLS setting.")

    return parsed
