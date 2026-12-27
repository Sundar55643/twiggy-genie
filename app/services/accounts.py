"""Shared registration, login, and profile persistence services."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets
from collections.abc import Mapping
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.repositories import accounts as account_repository
from app.schemas.accounts import ProfileResponse, ProfileUpdateRequest, SignupRequest
from app.security.tokens import generate_bearer_token, hash_bearer_token

_SCRYPT_N = 1 << 14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_KEY_LENGTH = 32
_SCRYPT_SALT_LENGTH = 16


class EmailAlreadyRegisteredError(ValueError):
    """Raised when an account already exists for a normalized email."""


class InvalidCredentialsError(ValueError):
    """Raised without distinguishing an unknown email from a wrong password."""


class ProfileNotFoundError(LookupError):
    """The authenticated account no longer has a profile row."""


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(_SCRYPT_SALT_LENGTH)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_KEY_LENGTH,
        maxmem=64 * 1024 * 1024,
    )
    encoded_salt = base64.urlsafe_b64encode(salt).decode("ascii").rstrip("=")
    encoded_digest = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${encoded_salt}${encoded_digest}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, n_text, r_text, p_text, salt_text, digest_text = stored_hash.split("$")
        if (
            algorithm != "scrypt"
            or int(n_text) != _SCRYPT_N
            or int(r_text) != _SCRYPT_R
            or int(p_text) != _SCRYPT_P
        ):
            return False
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        expected = base64.urlsafe_b64decode(digest_text + "=" * (-len(digest_text) % 4))
        if len(salt) != _SCRYPT_SALT_LENGTH or len(expected) != _SCRYPT_KEY_LENGTH:
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=_SCRYPT_KEY_LENGTH,
            maxmem=64 * 1024 * 1024,
        )
    except (ValueError, TypeError, binascii.Error):
        return False
    return hmac.compare_digest(actual, expected)


def _profile_response(row: Mapping[str, Any] | None) -> ProfileResponse:
    if row is None:
        raise ProfileNotFoundError("Profile not found.")
    return ProfileResponse(
        diet=str(row["diet"]),
        allergens=list(row["allergens"]),
        city=str(row["city"]),
        budget=int(row["budget"]),
        address=row["address"],
    )


def register_user(session: Session, signup: SignupRequest) -> str:
    token = generate_bearer_token()
    password_hash = _hash_password(signup.password)
    try:
        account_repository.create_registered_user(
            session,
            email=signup.email,
            password_hash=password_hash,
            diet=signup.diet,
            allergens=signup.allergens,
            city=signup.city,
            budget=signup.budget,
            token_hash=hash_bearer_token(token),
        )
    except IntegrityError:
        raise EmailAlreadyRegisteredError(
            "An account with this email already exists. Please log in."
        ) from None
    return token


def login_user(session: Session, *, email: str, password: str) -> str:
    token = generate_bearer_token()
    with session.begin():
        credentials = account_repository.get_credentials(session, email=email)
        if credentials is None or not _verify_password(
            password, str(credentials["password_hash"])
        ):
            raise InvalidCredentialsError("Email or password is incorrect.")
        account_repository.insert_api_token(
            session,
            user_id=int(credentials["id"]),
            token_hash=hash_bearer_token(token),
        )
    return token


def get_user_profile(session: Session, *, user_id: int) -> ProfileResponse:
    return _profile_response(account_repository.get_profile(session, user_id=user_id))


def update_user_profile(
    session: Session,
    *,
    user_id: int,
    profile: ProfileUpdateRequest,
) -> ProfileResponse:
    updated = account_repository.update_profile(
        session,
        user_id=user_id,
        diet=profile.diet,
        allergens=profile.allergens,
        city=profile.city,
        budget=profile.budget,
        address=profile.address,
    )
    return _profile_response(updated)
