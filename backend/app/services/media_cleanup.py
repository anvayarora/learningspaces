"""Persistent, retryable LiveKit room cleanup for ended class sessions.

The database state changes to `ended` before this module runs. New tokens are
therefore refused while cleanup is in progress. Cleanup state is stored on the
session row so a failure survives a restart and can be retried safely.

This stays in-process and bounded: one API worker, at most three provider
attempts per termination, one attempt per manual retry.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict
from app.db.session import SessionFactory
from app.models.classroom import ClassSession
from app.models.enums import MediaCleanupStatus, SessionStatus
from app.services.video import VideoService

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


async def cleanup_session_media(
    session: AsyncSession,
    class_session: ClassSession,
    video: VideoService,
    *,
    max_attempts: int | None = None,
) -> bool:
    """Terminate the media room, persisting each attempt before the call.

    Returns True only when LiveKit confirms cleanup or there is no provider to
    clean. A failed cycle leaves `pending`/`failed`, never `complete`.
    """
    if class_session.status != SessionStatus.ENDED:
        raise Conflict("Media cleanup is only available for an ended session.")
    if class_session.media_cleanup_status == MediaCleanupStatus.COMPLETE:
        return True

    if not video.configured:
        # No LiveKit room can exist without configuration. Record completion so
        # the row does not stay pending forever.
        class_session.media_cleanup_status = MediaCleanupStatus.COMPLETE
        class_session.media_cleanup_updated_at = _now()
        await session.commit()
        await session.refresh(class_session)
        return True

    attempts = max_attempts or video.settings.livekit_cleanup_max_attempts
    attempts = max(1, attempts)
    identities = list(class_session.media_issued_identities or [])

    for attempt in range(1, attempts + 1):
        # Persist the attempt before the network call, so a crash still leaves a
        # recoverable pending row.
        class_session.media_cleanup_status = MediaCleanupStatus.PENDING
        class_session.media_cleanup_attempts += 1
        class_session.media_cleanup_updated_at = _now()
        await session.commit()

        if await video.terminate_room(class_session.livekit_room_name, identities):
            class_session.media_cleanup_status = MediaCleanupStatus.COMPLETE
            class_session.media_cleanup_updated_at = _now()
            await session.commit()
            await session.refresh(class_session)
            return True

        if attempt < attempts:
            await asyncio.sleep(0.25 * attempt)

    class_session.media_cleanup_status = MediaCleanupStatus.FAILED
    class_session.media_cleanup_updated_at = _now()
    await session.commit()
    await session.refresh(class_session)
    logger.warning(
        "livekit cleanup remains pending after retries",
        extra={
            "session_id": str(class_session.id),
            "attempts": class_session.media_cleanup_attempts,
        },
    )
    return False


async def resume_pending_media_cleanup(
    video: VideoService, *, limit: int = 10
) -> int:
    """Best-effort startup recovery for cleanup that failed before a restart.

    One attempt per row. The manual retry endpoint remains available for rows
    that still fail. Errors never stop application startup.
    """
    if not video.configured:
        return 0
    cleaned = 0
    try:
        async with SessionFactory() as session:
            rows = (
                (
                    await session.execute(
                        select(ClassSession)
                        .where(
                            ClassSession.status == SessionStatus.ENDED,
                            ClassSession.media_cleanup_status.in_(
                                [
                                    MediaCleanupStatus.PENDING,
                                    MediaCleanupStatus.FAILED,
                                ]
                            ),
                        )
                        .order_by(ClassSession.media_cleanup_updated_at.asc().nullsfirst())
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
            for class_session in rows:
                try:
                    if await cleanup_session_media(
                        session, class_session, video, max_attempts=1
                    ):
                        cleaned += 1
                except Exception:  # noqa: BLE001 - keep scanning other rows
                    await session.rollback()
                    logger.exception(
                        "media cleanup recovery failed",
                        extra={"session_id": str(class_session.id)},
                    )
    except Exception:  # noqa: BLE001 - startup must continue without the database
        logger.exception("media cleanup recovery could not query sessions")
    return cleaned
