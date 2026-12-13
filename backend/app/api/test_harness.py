"""Gated test harness pages for manual video and classroom checks.

The pages are plain HTML/JavaScript. They use the real authentication and
classroom APIs. Disabled by default; enable only in approved test environments.
The pinned LiveKit browser SDK is served from the repository, not a CDN.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.core.config import Settings, get_settings

router = APIRouter(include_in_schema=False)
logger = logging.getLogger(__name__)

_NO_INDEX = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}

# Only these packaged assets are served. Do not turn this into a directory
# listing or accept arbitrary paths.
_VENDOR_FILES = {
    "livekit-client.umd.min.js": "text/javascript; charset=utf-8",
    "LICENSE-livekit-client.txt": "text/plain; charset=utf-8",
    "VERSION.txt": "text/plain; charset=utf-8",
}


def _harness_root(settings: Settings) -> Path:
    if settings.test_harness_dir:
        return Path(settings.test_harness_dir)
    # Local development: backend/ -> repository root -> test-harness/.
    return Path(__file__).resolve().parents[3] / "test-harness"


def _file(settings: Settings, name: str, media_type: str) -> FileResponse:
    if not settings.test_harness_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    path = _harness_root(settings) / name
    if not path.is_file():
        logger.error("test harness file is missing", extra={"path": str(path)})
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, media_type=media_type, headers=_NO_INDEX)


@router.get("/test")
@router.get("/test/")
async def harness_index(settings: Settings = Depends(get_settings)) -> FileResponse:
    return _file(settings, "index.html", "text/html")


@router.get("/test/classroom")
async def classroom_harness(settings: Settings = Depends(get_settings)) -> FileResponse:
    return _file(settings, "classroom.html", "text/html")


@router.get("/test/vendor/{name}")
async def harness_vendor(
    name: str, settings: Settings = Depends(get_settings)
) -> FileResponse:
    media_type = _VENDOR_FILES.get(name)
    if media_type is None:
        raise HTTPException(status_code=404, detail="Not found")
    return _file(settings, f"vendor/{name}", media_type)
