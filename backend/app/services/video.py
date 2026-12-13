"""LiveKit room access tokens and room lifecycle.

Tokens are created with the official LiveKit Python SDK (`livekit-api`). Media
never passes through this backend: browsers connect to LiveKit Cloud directly.
Credentials stay in the server environment.

Ending a class needs two provider effects: disconnect connected participants and
stop stale tokens from rejoining. `DeleteRoom` disconnects participants. On
LiveKit Cloud `RemoveParticipant` also revokes that participant's tokens, so we
call it for every identity that received a token before deleting the room. The
database records which identities were issued tokens for this reason.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import timedelta

import aiohttp
from livekit.api import (
    AccessToken,
    DeleteRoomRequest,
    LiveKitAPI,
    RoomParticipantIdentity,
    VideoGrants,
)

from app.core.config import Settings
from app.core.errors import ProviderUnavailable
from app.models.enums import UserRole
from app.models.user import User

logger = logging.getLogger(__name__)

AUDIO_VIDEO_SOURCES = ["camera", "microphone"]
TEACHER_SOURCES = [*AUDIO_VIDEO_SOURCES, "screen_share", "screen_share_audio"]


@dataclass(frozen=True)
class RoomToken:
    token: str
    url: str
    room: str
    identity: str
    role: str
    expires_in: int


def _is_manager(role: str) -> bool:
    return role in (UserRole.TEACHER, UserRole.ADMIN)


def publish_sources(role: str) -> list[str]:
    """Students publish camera and microphone; teachers can also share screens."""
    return TEACHER_SOURCES if _is_manager(role) else AUDIO_VIDEO_SOURCES


def _is_not_found(exc: Exception) -> bool:
    """A missing room or participant is already cleaned up."""
    status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    if status == 404:
        return True
    text = str(exc).lower()
    return "not found" in text or "does not exist" in text


class VideoService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def configured(self) -> bool:
        return bool(
            self.settings.livekit_url
            and self.settings.livekit_api_key
            and self.settings.livekit_api_secret
        )

    def create_room_token(
        self, *, user: User, room: str, role: str, ttl_seconds: int | None = None
    ) -> RoomToken:
        if not self.configured:
            raise ProviderUnavailable(
                "Video is not configured yet. Set LIVEKIT_URL, LIVEKIT_API_KEY and "
                "LIVEKIT_API_SECRET."
            )

        ttl = ttl_seconds or self.settings.livekit_token_ttl_seconds
        identity = f"user-{user.id}"
        grants = VideoGrants(
            room=room,
            room_join=True,
            can_subscribe=True,
            can_publish=True,
            can_publish_data=True,
            can_publish_sources=publish_sources(role),
        )
        token = (
            AccessToken(
                self.settings.livekit_api_key, self.settings.livekit_api_secret
            )
            .with_identity(identity)
            .with_name(user.full_name)
            .with_ttl(timedelta(seconds=ttl))
            .with_metadata(
                json.dumps(
                    {
                        "role": role,
                        "organisation_id": str(user.organisation_id),
                    }
                )
            )
            .with_grants(grants)
            .to_jwt()
        )
        return RoomToken(
            token=token,
            url=self.settings.livekit_url or "",
            room=room,
            identity=identity,
            role=role,
            expires_in=ttl,
        )

    async def terminate_room(
        self, room: str, identities: list[str] | tuple[str, ...] = ()
    ) -> bool:
        """Revoke issued tokens, then delete the room.

        Returns False when LiveKit does not confirm the cleanup. Callers persist
        a pending state and retry; the database session is already ended, so a
        provider failure is reported, not raised.

        LiveKit Cloud uses the revocation cutoff (`revoke_token_ts`) to reject
        reconnects with tokens issued earlier. A missing participant or room is
        treated as already cleaned. Token values are never logged.
        """
        if not self.configured:
            return False

        api = LiveKitAPI(
            url=self.settings.livekit_url,
            api_key=self.settings.livekit_api_key,
            api_secret=self.settings.livekit_api_secret,
            # Do not hold the end-of-class request for the default 10 seconds.
            timeout=aiohttp.ClientTimeout(total=5),
        )
        revoked = 0
        try:
            for identity in sorted(set(identities)):
                try:
                    # Omit revoke_token_ts: LiveKit Cloud then uses its own
                    # current time with the documented one-minute buffer, which
                    # avoids a clock-skew rejection from this host.
                    await api.room.remove_participant(
                        RoomParticipantIdentity(room=room, identity=identity)
                    )
                except Exception as exc:  # noqa: BLE001 - classify provider errors
                    if not _is_not_found(exc):
                        raise
                revoked += 1
            try:
                await api.room.delete_room(DeleteRoomRequest(room=room))
            except Exception as exc:  # noqa: BLE001
                if not _is_not_found(exc):
                    raise
            return True
        except Exception:  # noqa: BLE001 - provider failure must not break end
            logger.exception(
                "livekit media cleanup failed",
                extra={"room": room, "identities": len(identities)},
            )
            return False
        finally:
            await api.aclose()

    async def close_room(self, room: str) -> bool:
        """Delete a room without tracked identities (compatibility helper)."""
        return await self.terminate_room(room)
