from __future__ import annotations

import json
from types import SimpleNamespace

from app.core.rate_limit import RateLimitMiddleware, SlidingWindowLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_sliding_window_allows_then_blocks_and_recovers():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(clock=clock)
    assert limiter.check("auth:1.2.3.4", limit=2, window_seconds=60) is None
    assert limiter.check("auth:1.2.3.4", limit=2, window_seconds=60) is None
    retry_after = limiter.check("auth:1.2.3.4", limit=2, window_seconds=60)
    assert retry_after is not None and retry_after >= 1

    # A different key is independent.
    assert limiter.check("auth:5.6.7.8", limit=2, window_seconds=60) is None

    clock.now += 61
    assert limiter.check("auth:1.2.3.4", limit=2, window_seconds=60) is None


async def _inner_app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


async def _run(instance: RateLimitMiddleware, method: str, path: str) -> list[dict]:
    messages: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "client": ("1.2.3.4", 1234),
        "headers": [],
    }
    await instance(scope, receive, send)
    return messages


async def test_middleware_rejects_after_limit_and_sets_retry_after():
    settings = SimpleNamespace(
        rate_limit_enabled=True,
        auth_rate_limit_requests=1,
        auth_rate_limit_window_seconds=60,
        upload_rate_limit_requests=1,
        upload_rate_limit_window_seconds=60,
    )
    middleware = RateLimitMiddleware(_inner_app, settings=settings)
    first = await _run(middleware, "POST", "/api/v1/auth/login")
    assert first[0]["status"] == 200

    limited = await _run(middleware, "POST", "/api/v1/auth/login")
    assert limited[0]["status"] == 429
    headers = dict(limited[0]["headers"])
    assert b"retry-after" in headers
    body = json.loads(limited[1]["body"])
    assert body["error"]["code"] == "rate_limited"


async def test_middleware_ignores_unrelated_paths():
    settings = SimpleNamespace(
        rate_limit_enabled=True,
        auth_rate_limit_requests=1,
        auth_rate_limit_window_seconds=60,
        upload_rate_limit_requests=1,
        upload_rate_limit_window_seconds=60,
    )
    middleware = RateLimitMiddleware(_inner_app, settings=settings)
    for _ in range(3):
        messages = await _run(middleware, "GET", "/api/v1/classrooms")
        assert messages[0]["status"] == 200
