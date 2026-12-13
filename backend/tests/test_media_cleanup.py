"""Unit tests for persistent, bounded LiveKit cleanup."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import Conflict
from app.models.enums import MediaCleanupStatus, SessionStatus
from app.services.media_cleanup import cleanup_session_media


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0
        self.refreshed = []

    async def commit(self) -> None:
        self.commits += 1

    async def refresh(self, instance) -> None:
        self.refreshed.append(instance)


class FakeVideo:
    configured = True

    def __init__(self, outcomes: list[bool], max_attempts: int = 3) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[tuple[str, list[str]]] = []
        self.settings = SimpleNamespace(livekit_cleanup_max_attempts=max_attempts)

    async def terminate_room(self, room: str, identities=()) -> bool:
        self.calls.append((room, list(identities)))
        return self._outcomes.pop(0) if self._outcomes else False


def _class_session():
    return SimpleNamespace(
        id=uuid.uuid4(),
        status=SessionStatus.ENDED,
        livekit_room_name="ls-room",
        media_cleanup_status=MediaCleanupStatus.NOT_REQUIRED,
        media_cleanup_attempts=0,
        media_cleanup_updated_at=None,
        media_issued_identities=["user-one", "user-two"],
    )


async def test_successful_cleanup_is_persisted_and_short_circuits():
    db, video, row = FakeSession(), FakeVideo([True]), _class_session()
    assert await cleanup_session_media(db, row, video) is True
    assert row.media_cleanup_status == MediaCleanupStatus.COMPLETE
    assert row.media_cleanup_attempts == 1
    assert video.calls == [("ls-room", ["user-one", "user-two"])]
    # Persist-before-call plus the completion write.
    assert db.commits == 2

    # A repeated termination request does not call LiveKit again.
    assert await cleanup_session_media(db, row, video) is True
    assert len(video.calls) == 1
    assert db.commits == 2


async def test_provider_failure_is_bounded_and_reported_as_failed():
    db, video, row = FakeSession(), FakeVideo([False, False, False]), _class_session()
    assert await cleanup_session_media(db, row, video) is False
    assert row.media_cleanup_status == MediaCleanupStatus.FAILED
    assert row.media_cleanup_attempts == 3
    assert len(video.calls) == 3


async def test_timeout_failure_stays_pending_during_attempts_then_failed():
    db, video, row = FakeSession(), FakeVideo([False], max_attempts=1), _class_session()
    assert await cleanup_session_media(db, row, video) is False
    assert row.media_cleanup_status == MediaCleanupStatus.FAILED
    assert row.media_cleanup_attempts == 1
    # Attempt was persisted before the provider call.
    assert db.commits == 2


async def test_retry_after_failure_completes_idempotently():
    db, video, row = FakeSession(), FakeVideo([False, False, True]), _class_session()
    video.settings.livekit_cleanup_max_attempts = 2
    assert await cleanup_session_media(db, row, video) is False
    assert row.media_cleanup_status == MediaCleanupStatus.FAILED
    # Manual retry uses one provider attempt and can still succeed.
    assert await cleanup_session_media(db, row, video, max_attempts=1) is True
    assert row.media_cleanup_status == MediaCleanupStatus.COMPLETE
    assert row.media_cleanup_attempts == 3
    assert await cleanup_session_media(db, row, video, max_attempts=1) is True
    assert len(video.calls) == 3


async def test_unconfigured_video_marks_complete_without_provider_call():
    db, row = FakeSession(), _class_session()
    video = SimpleNamespace(configured=False, settings=SimpleNamespace())
    assert await cleanup_session_media(db, row, video) is True
    assert row.media_cleanup_status == MediaCleanupStatus.COMPLETE
    assert row.media_cleanup_attempts == 0


async def test_cleanup_requires_an_ended_session():
    db, video, row = FakeSession(), FakeVideo([True]), _class_session()
    row.status = SessionStatus.LIVE
    with pytest.raises(Conflict):
        await cleanup_session_media(db, row, video)
    assert video.calls == []
