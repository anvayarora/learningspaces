from __future__ import annotations

from app.api import health as health_module


class FakeRedis:
    def __init__(self, ok: bool) -> None:
        self.ok = ok

    async def ping(self) -> bool:
        return self.ok


def test_liveness(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"]


def test_readiness_reports_dependencies_without_details(client, monkeypatch):
    async def db_ok() -> bool:
        return True

    monkeypatch.setattr(health_module, "ping_database", db_ok)
    monkeypatch.setattr(health_module, "get_redis", lambda: FakeRedis(True))

    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body == {"status": "ready", "checks": {"database": True, "redis": True}}
    assert "postgres" not in response.text.lower()
    assert "password" not in response.text.lower()


def test_readiness_fails_when_redis_is_down(client, monkeypatch):
    async def db_ok() -> bool:
        return True

    monkeypatch.setattr(health_module, "ping_database", db_ok)
    monkeypatch.setattr(health_module, "get_redis", lambda: FakeRedis(False))

    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["checks"] == {"database": True, "redis": False}


def test_readiness_fails_when_database_is_down(client, monkeypatch):
    async def db_down() -> bool:
        return False

    monkeypatch.setattr(health_module, "ping_database", db_down)
    monkeypatch.setattr(health_module, "get_redis", lambda: FakeRedis(True))

    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"


def test_request_id_is_echoed_and_validated(client):
    response = client.get("/health", headers={"X-Request-ID": "trace-123"})
    assert response.headers["X-Request-ID"] == "trace-123"

    too_long = "x" * 500
    response = client.get("/health", headers={"X-Request-ID": too_long})
    assert response.headers["X-Request-ID"] != too_long
    assert len(response.headers["X-Request-ID"]) <= 64


def test_unknown_route_uses_error_envelope(client):
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "not_found"
    assert body["request_id"]


def test_validation_errors_use_error_envelope(client):
    response = client.post("/api/v1/auth/login", json={"email": "not-an-email"})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert isinstance(body["error"]["details"], list)


def test_openapi_contains_core_paths(client):
    spec = client.get("/openapi.json").json()
    for path in (
        "/health",
        "/ready",
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/classrooms",
        "/api/v1/classrooms/{classroom_id}/join",
        "/api/v1/canvases/{canvas_id}/events",
        "/api/v1/assessments/{assessment_id}/approve",
        "/api/v1/approvals",
    ):
        assert path in spec["paths"]
    assert spec["info"]["title"]
