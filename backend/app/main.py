"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import get_redis, get_storage, get_task_runner
from app.api.health import router as health_router
from app.api.test_harness import router as test_harness_router
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.rate_limit import RateLimitMiddleware
from app.db.session import dispose_engine
from app.services.media_cleanup import resume_pending_media_cleanup
from app.services.video import VideoService

logger = logging.getLogger(__name__)

settings = get_settings()
configure_logging(settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.is_production:
        settings.production_safety_checks()
    # Ensure bind-mounted storage exists before the first upload.
    root = get_storage().root
    for category in ("uploads", "ocr", "materials"):
        (root / category).mkdir(parents=True, exist_ok=True)

    if not settings.livekit_configured:
        logger.warning("LiveKit is not configured; video endpoints return unavailable.")
    if settings.llm_provider == "groq" and not settings.groq_api_key:
        logger.warning("LLM_PROVIDER=groq but GROQ_API_KEY is empty.")
    if settings.ocr_provider == "azure" and not settings.azure_ocr_configured:
        logger.warning("OCR_PROVIDER=azure but Azure endpoints are not configured.")

    # Recover room cleanup that failed before the last restart. This is a small
    # bounded background sweep; startup does not wait for LiveKit.
    recovery_task: asyncio.Task | None = None
    if settings.livekit_configured:
        recovery_task = asyncio.create_task(
            resume_pending_media_cleanup(VideoService(settings))
        )

    yield

    if recovery_task is not None:
        recovery_task.cancel()
        with suppress(asyncio.CancelledError):
            await recovery_task
    await get_task_runner().shutdown()
    await get_redis().close()
    await dispose_engine()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description=(
        "LearnSpaces P0 backend. Authentication, multi-tenancy, classrooms, "
        "canvases, submissions, knowledge bases, lesson planning, assessments and "
        "teacher approval workflows."
    ),
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
    openapi_url="/openapi.json",
)

app.add_middleware(RateLimitMiddleware, settings=settings)
app.add_middleware(RequestContextMiddleware)
if settings.allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

install_error_handlers(app)
app.include_router(health_router)
app.include_router(test_harness_router)
app.include_router(api_router, prefix=settings.api_prefix)


@app.get("/", include_in_schema=False)
async def root() -> dict:
    return {
        "name": settings.app_name,
        "docs": "/docs",
        "health": "/health",
        "api": settings.api_prefix,
    }
