"""In-process request throttling for public endpoints.

P0 runs one worker, so a small in-memory sliding window is enough to protect
authentication and upload endpoints before they are exposed through Nginx. A
shared limiter (Redis) is a later step; the interface stays the same.
"""

from __future__ import annotations

import json
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.errors import error_body

AUTH_PATHS = {"/api/v1/auth/login", "/api/v1/auth/register"}
UPLOAD_METHOD = "POST"


@dataclass
class SlidingWindowLimiter:
    """Fixed-size sliding window per key. Clock is injectable for tests."""

    clock: Callable[[], float] = time.monotonic
    _windows: dict[str, deque[float]] = field(default_factory=dict)

    def check(self, key: str, *, limit: int, window_seconds: int) -> int | None:
        """Return None when allowed, else the number of seconds to wait."""
        now = self.clock()
        window = self._windows.setdefault(key, deque())
        cutoff = now - window_seconds
        while window and window[0] <= cutoff:
            window.popleft()
        if len(window) < limit:
            window.append(now)
            return None
        retry_after = max(1, int(window[0] + window_seconds - now) + 1)
        return retry_after

    def reset(self) -> None:
        self._windows.clear()


def _bucket_for(method: str, path: str) -> str | None:
    if method == "POST" and path in AUTH_PATHS:
        return "auth"
    if method == UPLOAD_METHOD and (
        path.endswith("/submissions") or path.endswith("/knowledge/documents")
    ):
        return "upload"
    return None


class RateLimitMiddleware:
    """Reject bursts on authentication and upload routes with HTTP 429."""

    def __init__(self, app: ASGIApp, settings) -> None:
        self.app = app
        self.settings = settings
        self.limiter = SlidingWindowLimiter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.settings.rate_limit_enabled:
            await self.app(scope, receive, send)
            return

        bucket = _bucket_for(scope.get("method", ""), scope.get("path", ""))
        if bucket is None:
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        address = client[0] if client else "unknown"
        if bucket == "auth":
            limit = self.settings.auth_rate_limit_requests
            window = self.settings.auth_rate_limit_window_seconds
        else:
            limit = self.settings.upload_rate_limit_requests
            window = self.settings.upload_rate_limit_window_seconds

        retry_after = self.limiter.check(
            f"{bucket}:{address}", limit=limit, window_seconds=window
        )
        if retry_after is not None:
            body = error_body(
                "rate_limited",
                "Too many requests. Wait and try again.",
                {"retry_after_seconds": retry_after},
            )
            payload = json.dumps(body).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(payload)).encode()),
                        (b"retry-after", str(retry_after).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": payload})
            return

        await self.app(scope, receive, send)
