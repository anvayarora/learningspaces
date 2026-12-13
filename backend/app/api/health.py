"""Liveness and readiness endpoints. No secrets or infrastructure details."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from app.api.deps import get_redis
from app.db.session import ping_database

router = APIRouter(tags=["health"])


@router.get("/health")
async def liveness() -> dict:
    return {"status": "ok"}


@router.get("/ready")
async def readiness(response: Response) -> dict:
    database_ok = await ping_database()
    redis = get_redis()
    redis_ok = await redis.ping()
    ready = database_ok and redis_ok
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ready" if ready else "not_ready",
        "checks": {"database": database_ok, "redis": redis_ok},
    }
