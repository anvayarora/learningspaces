from __future__ import annotations

import jwt
import pytest

from app.core.config import Settings
from app.core.errors import AuthenticationRequired
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def _settings() -> Settings:
    return Settings(jwt_secret="unit-test-secret-" + "x" * 24)


def test_password_hash_roundtrip():
    password = "correct horse battery staple"
    digest = hash_password(password)
    assert digest != password
    assert digest.startswith("$argon2")
    assert verify_password(password, digest) is True
    assert verify_password("wrong password", digest) is False


def test_malformed_hash_is_rejected_without_crashing():
    assert verify_password("anything", "not-a-hash") is False


def test_access_token_roundtrip():
    settings = _settings()
    token, expires_in = create_access_token(
        settings, user_id="user-1", organisation_id="org-1", role="teacher"
    )
    assert expires_in > 0
    claims = decode_access_token(settings, token)
    assert claims["sub"] == "user-1"
    assert claims["org"] == "org-1"
    assert claims["role"] == "teacher"
    assert claims["type"] == "access"


def test_expired_token_is_rejected():
    settings = _settings()
    token, _ = create_access_token(
        settings, user_id="u", organisation_id="o", role="student", expires_minutes=-1
    )
    with pytest.raises(AuthenticationRequired):
        decode_access_token(settings, token)


def test_token_signed_with_another_secret_is_rejected():
    settings = _settings()
    other = Settings(jwt_secret="another-secret-" + "y" * 24)
    token, _ = create_access_token(other, user_id="u", organisation_id="o", role="student")
    with pytest.raises(AuthenticationRequired):
        decode_access_token(settings, token)


def test_wrong_token_type_is_rejected():
    settings = _settings()
    token = jwt.encode(
        {
            "sub": "u",
            "org": "o",
            "role": "student",
            "type": "refresh",
            "exp": 9_999_999_999,
            "iat": 1,
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationRequired):
        decode_access_token(settings, token)
