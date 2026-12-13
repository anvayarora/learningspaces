from __future__ import annotations

import json
import uuid

import jwt
import pytest

from app.core.config import Settings
from app.core.errors import ProviderUnavailable
from app.models.enums import UserRole
from app.models.user import User
from app.services import video as video_module
from app.services.video import VideoService, publish_sources


def _user(role: str) -> User:
    return User(
        id=uuid.uuid4(),
        organisation_id=uuid.uuid4(),
        email=f"{role}@example.com",
        full_name=f"{role} user",
        role=role,
        password_hash="x",
        is_active=True,
    )


def _settings(**overrides) -> Settings:
    base = {
        "jwt_secret": "video-test-secret-" + "z" * 20,
        "livekit_url": "wss://example.livekit.cloud",
        "livekit_api_key": "lk-key",
        "livekit_api_secret": "lk-secret-value-with-at-least-32-bytes",
    }
    base.update(overrides)
    return Settings(**base)


def _claims(token: str, settings: Settings) -> dict:
    return jwt.decode(token, settings.livekit_api_secret, algorithms=["HS256"])


def test_unconfigured_video_is_explicitly_unavailable():
    service = VideoService(
        Settings(livekit_url=None, livekit_api_key=None, livekit_api_secret=None)
    )
    assert service.configured is False
    with pytest.raises(ProviderUnavailable):
        service.create_room_token(user=_user(UserRole.STUDENT), room="room-1", role="student")


def test_teacher_token_uses_official_sdk_claims():
    settings = _settings()
    teacher = _user(UserRole.TEACHER)
    token = VideoService(settings).create_room_token(
        user=teacher, room="ls-room", role="teacher", ttl_seconds=600
    )

    claims = _claims(token.token, settings)
    assert claims["iss"] == "lk-key"
    assert claims["sub"] == f"user-{teacher.id}"
    assert claims["name"] == teacher.full_name
    assert claims["video"]["room"] == "ls-room"
    assert claims["video"]["roomJoin"] is True
    assert claims["video"]["canPublish"] is True
    assert claims["video"]["canSubscribe"] is True
    assert "screen_share" in claims["video"]["canPublishSources"]
    assert claims["exp"] - claims["nbf"] == 600
    assert json.loads(claims["metadata"])["role"] == "teacher"
    assert token.expires_in == 600


def test_student_token_can_publish_audio_and_video_only():
    settings = _settings()
    token = VideoService(settings).create_room_token(
        user=_user(UserRole.STUDENT), room="ls-room", role="student"
    )
    claims = _claims(token.token, settings)
    assert claims["video"]["roomJoin"] is True
    assert claims["video"]["canPublish"] is True
    assert claims["video"]["canPublishSources"] == ["camera", "microphone"]
    assert claims["video"]["canSubscribe"] is True


def test_publish_sources_by_role():
    assert publish_sources("student") == ["camera", "microphone"]
    assert "screen_share" in publish_sources("teacher")
    assert "screen_share" in publish_sources("admin")


class FakeAPI:
    instances: list[FakeAPI] = []

    def __init__(self, *args, **kwargs) -> None:
        self.room = self
        self.calls: list[tuple] = []
        self.fail_delete = False
        self.fail_revoke = False
        FakeAPI.instances.append(self)

    async def remove_participant(self, request):
        self.calls.append(
            ("revoke", request.room, request.identity, request.revoke_token_ts)
        )
        if self.fail_revoke:
            raise RuntimeError("provider down")

    async def delete_room(self, request):
        self.calls.append(("delete", request.room))
        if self.fail_delete:
            raise RuntimeError("provider down")

    async def aclose(self) -> None:
        return None


def _install_fake_api(monkeypatch) -> None:
    FakeAPI.instances.clear()
    monkeypatch.setattr(video_module, "LiveKitAPI", FakeAPI)


def test_default_token_ttl_is_ten_minutes():
    service = VideoService(_settings())
    token = service.create_room_token(
        user=_user(UserRole.STUDENT), room="ls-room", role="student"
    )
    assert token.expires_in == 600
    assert service.settings.livekit_token_ttl_seconds == 600


async def test_terminate_room_revokes_tokens_before_deleting(monkeypatch):
    _install_fake_api(monkeypatch)
    service = VideoService(_settings())
    assert await service.terminate_room("ls-room", ["user-b", "user-a", "user-a"]) is True
    calls = FakeAPI.instances[-1].calls
    assert [call[0] for call in calls] == ["revoke", "revoke", "delete"]
    assert calls[0][2] == "user-a"
    assert calls[1][2] == "user-b"
    assert calls[0][3] == 0  # default LiveKit Cloud revocation cutoff
    assert calls[2] == ("delete", "ls-room")


async def test_terminate_room_reports_provider_failure(monkeypatch):
    _install_fake_api(monkeypatch)
    service = VideoService(_settings())

    class BrokenAPI(FakeAPI):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self.fail_delete = True

    monkeypatch.setattr(video_module, "LiveKitAPI", BrokenAPI)
    assert await service.terminate_room("ls-room", ["user-a"]) is False


async def test_terminate_room_treats_missing_room_as_cleaned(monkeypatch):
    _install_fake_api(monkeypatch)

    class MissingAPI(FakeAPI):
        async def delete_room(self, request):
            raise RuntimeError("room not found")

    monkeypatch.setattr(video_module, "LiveKitAPI", MissingAPI)
    assert await VideoService(_settings()).terminate_room("gone") is True


async def test_terminate_room_is_noop_without_configuration():
    service = VideoService(Settings(livekit_url=None))
    assert await service.terminate_room("ls-room", ["user-a"]) is False
    assert await service.close_room("ls-room") is False
