"""Evaluator bearer-token generation and one-way hashing."""

from __future__ import annotations

import hashlib
import secrets


def generate_bearer_token() -> str:
    """Return a URL-safe bearer token with 256 bits of cryptographic randomness."""
    return secrets.token_urlsafe(32)


def hash_bearer_token(token: str) -> str:
    """Return the lowercase SHA-256 hex digest used by the api_tokens table."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
