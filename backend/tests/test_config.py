from __future__ import annotations

import ssl
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings

ENV_KEYS = {
    "APP_NAME",
    "APP_ENV",
    "APP_HOST",
    "APP_PORT",
    "APP_BASE_URL",
    "DATABASE_URL",
    "DATABASE_SSL_MODE",
    "DATABASE_CA_CERT_PATH",
    "REDIS_URL",
    "JWT_SECRET",
    "JWT_ACCESS_TOKEN_EXPIRY",
    "STORAGE_ROOT",
    "MAX_UPLOAD_SIZE",
    "LLM_PROVIDER",
    "GROQ_API_KEY",
    "GROQ_MODEL",
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "TEST_HARNESS_ENABLED",
    "OCR_PROVIDER",
    "OCR_AZURE_ENABLED",
    "AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT",
    "AZURE_DOCUMENT_INTELLIGENCE_KEY",
    "RATE_LIMIT_ENABLED",
    "LOG_LEVEL",
}


def test_env_template_documents_required_variables():
    template = Path(__file__).resolve().parents[2] / ".env.example"
    text = template.read_text()
    missing = [key for key in ENV_KEYS if f"{key}=" not in text]
    assert missing == []


def test_database_url_must_use_async_postgres():
    with pytest.raises(ValidationError):
        Settings(database_url="sqlite+aiosqlite:///local.db")
    with pytest.raises(ValidationError):
        Settings(database_url="postgresql+psycopg://user:pass@host/db")


def test_ssl_modes():
    disabled = Settings(database_url="postgresql+asyncpg://u:p@h/db", database_ssl_mode="disable")
    assert disabled.database_connect_args() == {}

    required = Settings(database_url="postgresql+asyncpg://u:p@h/db", database_ssl_mode="require")
    assert required.database_connect_args()["ssl"] == "require"

    verified = Settings(
        database_url="postgresql+asyncpg://u:p@h/db", database_ssl_mode="verify-full"
    )
    context = verified.database_connect_args()["ssl"]
    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname is True
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_production_refuses_unsafe_configuration():
    unsafe = Settings(
        app_env="production",
        jwt_secret="change-me",
        database_ssl_mode="require",
    )
    with pytest.raises(RuntimeError):
        unsafe.production_safety_checks()

    safe = Settings(
        app_env="production",
        jwt_secret="a" * 48,
        database_ssl_mode="verify-full",
    )
    safe.production_safety_checks()
