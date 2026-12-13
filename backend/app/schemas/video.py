"""Video token response schemas."""

from __future__ import annotations

import uuid

from pydantic import BaseModel


class VideoTokenResponse(BaseModel):
    url: str
    room: str
    token: str
    identity: str
    role: str
    expires_in: int
    session_id: uuid.UUID
