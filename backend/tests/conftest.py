"""Local test configuration.

Only database-independent tests run here. PostgreSQL integration tests live in
tests/integration and need an isolated TEST_DATABASE_URL (never production).
"""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET", "test-secret-value-that-is-long-enough-123456")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://learnspaces_app:test@127.0.0.1:5432/learnspaces_test",
)
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/15")
os.environ.setdefault("STORAGE_ROOT", tempfile.mkdtemp(prefix="learnspaces-test-"))
os.environ.setdefault("LLM_PROVIDER", "mock")
os.environ.setdefault("OCR_PROVIDER", "mock")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def settings():
    return get_settings()
