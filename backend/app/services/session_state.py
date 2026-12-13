"""Classroom session state machine.

Pure functions with no database access, so they are easy to unit test locally.
"""

from __future__ import annotations

from app.core.errors import Conflict
from app.models.enums import SessionStatus

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    SessionStatus.SCHEDULED: {SessionStatus.LIVE, SessionStatus.CANCELLED},
    SessionStatus.LIVE: {SessionStatus.ENDED},
    SessionStatus.ENDED: set(),
    SessionStatus.CANCELLED: set(),
}


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, set())


def assert_transition(current: str, target: str) -> None:
    if not can_transition(current, target):
        raise Conflict(
            f"Cannot change session state from '{current}' to '{target}'.",
            details={"current": current, "requested": target},
        )
