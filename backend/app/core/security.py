"""Password hashing and JWT access tokens."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import Settings
from app.core.errors import AuthenticationRequired

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
    except Exception:  # malformed stored hash must not crash the request
        return False


def create_access_token(
    settings: Settings,
    *,
    user_id: str,
    organisation_id: str,
    role: str,
    expires_minutes: int | None = None,
) -> tuple[str, int]:
    now = datetime.now(UTC)
    minutes = expires_minutes or settings.jwt_access_token_expiry
    expires_at = now + timedelta(minutes=minutes)
    claims = {
        "sub": user_id,
        "org": organisation_id,
        "role": role,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, int((expires_at - now).total_seconds())


def decode_access_token(settings: Settings, token: str) -> dict[str, Any]:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "org", "role", "type"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationRequired("Access token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationRequired("Access token is invalid.") from exc
    if claims.get("type") != "access":
        raise AuthenticationRequired("Token type is not accepted.")
    return claims
