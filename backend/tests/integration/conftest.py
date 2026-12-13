"""PostgreSQL integration test harness.

These tests never run on SQLite. They need a dedicated PostgreSQL test database
and run in CI against PostgreSQL 18 or on a machine with a dedicated test DB:

    export TEST_DATABASE_URL='postgresql+asyncpg://learnspaces_test_app:PASSWORD@learning-pg-01.postgres.database.azure.com:5432/learnspaces_test'
    export TEST_DATABASE_SSL_MODE=verify-full
    export TEST_DATABASE_CA_CERT_PATH=/path/to/azure-ca.pem
    pytest -m integration

The suite applies the real Alembic migrations to TEST_DATABASE_URL before it
runs, then truncates the tables between tests. Never point TEST_DATABASE_URL at
the production database.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    pytest.skip(
        "PostgreSQL integration tests need an isolated TEST_DATABASE_URL; SQLite is unsupported.",
        allow_module_level=True,
    )

from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.db.session import get_session  # noqa: E402
from app.main import app  # noqa: E402
from tests.synthetic_payloads import (  # noqa: E402
    organisation_registration_payload,
    user_creation_payload,
)

pytestmark = pytest.mark.integration

BACKEND_ROOT = Path(__file__).resolve().parents[2]

TABLES = (
    "approval_requests",
    "interventions",
    "knowledge_gaps",
    "learning_events",
    "answers",
    "assessment_attempts",
    "questions",
    "assessments",
    "lesson_plans",
    "knowledge_chunks",
    "knowledge_documents",
    "submissions",
    "canvas_events",
    "canvases",
    "class_sessions",
    "classroom_members",
    "classrooms",
    "users",
    "organisations",
)


def _test_settings() -> Settings:
    return Settings(
        app_env="test",
        jwt_secret=os.getenv("TEST_JWT_SECRET", "integration-test-secret-" + "q" * 32),
        database_url=TEST_DATABASE_URL,
        database_ssl_mode=os.getenv("TEST_DATABASE_SSL_MODE", "disable"),
        database_ca_cert_path=os.getenv("TEST_DATABASE_CA_CERT_PATH"),
    )


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    env = dict(os.environ)
    env["DATABASE_URL"] = TEST_DATABASE_URL
    env["DATABASE_SSL_MODE"] = os.getenv("TEST_DATABASE_SSL_MODE", "disable")
    if os.getenv("TEST_DATABASE_CA_CERT_PATH"):
        env["DATABASE_CA_CERT_PATH"] = os.environ["TEST_DATABASE_CA_CERT_PATH"]
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail(f"alembic upgrade head failed:\n{result.stderr}\n{result.stdout}")


@pytest.fixture(scope="function")
async def test_engine():
    settings = _test_settings()
    engine = create_async_engine(
        TEST_DATABASE_URL,
        pool_pre_ping=True,
        connect_args=settings.database_connect_args(),
    )
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture(scope="function")
def session_factory(test_engine):
    return async_sessionmaker(test_engine, expire_on_commit=False, autoflush=False)


@pytest.fixture(autouse=True)
async def clean_database(test_engine):
    yield
    async with test_engine.begin() as connection:
        await connection.execute(
            text(f"TRUNCATE TABLE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        )


@pytest.fixture
async def api(session_factory):
    async def override_session():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_session, None)


async def register_org(api: AsyncClient, name: str = "Test School") -> dict:
    response = await api.post(
        "/api/v1/auth/register",
        json=organisation_registration_payload(name),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def create_user(
    api: AsyncClient, token: str, *, email: str, role: str, name: str = "User"
) -> dict:
    response = await api.post(
        "/api/v1/users",
        headers={"Authorization": f"Bearer {token}"},
        json=user_creation_payload(email=email, role=role, name=name),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def login(api: AsyncClient, email: str) -> str:
    response = await api.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "strong-password-123"},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}
