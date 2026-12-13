"""Token response headers and absence of tokens in logs."""

from __future__ import annotations

import logging
import uuid
from types import SimpleNamespace

from fastapi import Response

from app.api.v1 import classrooms as module
from app.models.enums import SessionStatus, UserRole
from app.models.user import User
from app.services.video import RoomToken


class FakeVideo:
    def create_room_token(self, *, user, room, role):
        return RoomToken(
            token="super-secret-jwt-value",
            url="wss://example.livekit.cloud",
            room=room,
            identity=f"user-{user.id}",
            role=role,
            expires_in=600,
        )

    @property
    def configured(self) -> bool:
        return True


async def _no_commit(*args, **kwargs) -> None:
    return None


async def test_video_token_sets_no_store_headers(monkeypatch, caplog):
    user = User(
        id=uuid.uuid4(),
        organisation_id=uuid.uuid4(),
        email="student@example.com",
        full_name="Student",
        role=UserRole.STUDENT,
        password_hash="x",
        is_active=True,
    )
    class_session = SimpleNamespace(
        id=uuid.uuid4(),
        status=SessionStatus.LIVE,
        livekit_room_name="ls-room",
    )

    async def fake_access(*args, **kwargs):
        return SimpleNamespace(effective_role=UserRole.STUDENT)

    async def fake_get_session(*args, **kwargs):
        return class_session

    monkeypatch.setattr(module, "resolve_classroom_access", fake_access)
    monkeypatch.setattr(module.service, "get_session", fake_get_session)
    monkeypatch.setattr(module.service, "record_issued_identity", _no_commit)

    response = Response()
    with caplog.at_level(logging.DEBUG):
        result = await module.video_token(
            classroom_id=uuid.uuid4(),
            session_id=class_session.id,
            session=SimpleNamespace(),
            user=user,
            response=response,
            video=FakeVideo(),
        )

    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"
    assert result.token == "super-secret-jwt-value"
    assert "super-secret-jwt-value" not in caplog.text
    assert "super-secret-jwt-value" not in repr(response.headers)
