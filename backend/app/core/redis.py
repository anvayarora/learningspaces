"""Redis client with explicit failure handling.

Redis is a cache and realtime coordination service. The application must keep
working (with reduced realtime features) when Redis is unavailable, and it must
surface a clear error when Redis rejects writes because of memory pressure.
"""

from __future__ import annotations

import logging

import redis.asyncio as redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.config import Settings
from app.core.errors import DependencyUnavailable

logger = logging.getLogger(__name__)


class RedisUnavailable(DependencyUnavailable):
    code = "redis_unavailable"
    message = "Redis is unavailable."


class RedisMemoryExhausted(DependencyUnavailable):
    code = "redis_memory_exhausted"
    message = "Redis cannot accept writes because its memory limit was reached."


class RedisClient:
    """Small wrapper. The client is created lazily so imports never connect."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: redis.Redis | None = None

    @property
    def client(self) -> redis.Redis:
        if self._client is None:
            self._client = redis.from_url(
                self._settings.redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_timeout=self._settings.redis_socket_timeout,
                socket_connect_timeout=self._settings.redis_socket_timeout,
            )
        return self._client

    async def ping(self) -> bool:
        try:
            return bool(await self.client.ping())
        except (RedisConnectionError, RedisTimeoutError, RedisError, OSError) as exc:
            logger.warning("redis ping failed", extra={"error": str(exc)})
            return False

    async def set_json(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        try:
            await self.client.set(key, value, ex=ttl_seconds)
        except (RedisConnectionError, RedisTimeoutError, OSError) as exc:
            raise RedisUnavailable() from exc
        except RedisError as exc:
            if "OOM" in str(exc).upper():
                raise RedisMemoryExhausted() from exc
            raise RedisUnavailable() from exc

    async def get(self, key: str) -> str | None:
        try:
            return await self.client.get(key)
        except (RedisConnectionError, RedisTimeoutError, OSError) as exc:
            raise RedisUnavailable() from exc
        except RedisError as exc:
            raise RedisUnavailable() from exc

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
