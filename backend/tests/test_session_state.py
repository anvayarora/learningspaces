from __future__ import annotations

import pytest

from app.core.errors import Conflict
from app.models.enums import SessionStatus
from app.services.session_state import can_transition


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (SessionStatus.SCHEDULED, SessionStatus.LIVE),
        (SessionStatus.SCHEDULED, SessionStatus.CANCELLED),
        (SessionStatus.LIVE, SessionStatus.ENDED),
    ],
)
def test_allowed_transitions(current, target):
    assert can_transition(current, target) is True


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (SessionStatus.LIVE, SessionStatus.SCHEDULED),
        (SessionStatus.LIVE, SessionStatus.CANCELLED),
        (SessionStatus.ENDED, SessionStatus.LIVE),
        (SessionStatus.CANCELLED, SessionStatus.LIVE),
        (SessionStatus.SCHEDULED, SessionStatus.ENDED),
        (SessionStatus.SCHEDULED, SessionStatus.SCHEDULED),
    ],
)
def test_rejected_transitions(current, target):
    assert can_transition(current, target) is False


def test_assert_transition_raises_conflict():
    from app.services.session_state import assert_transition

    with pytest.raises(Conflict) as error:
        assert_transition(SessionStatus.ENDED, SessionStatus.LIVE)
    assert error.value.status_code == 409
    assert error.value.details == {"current": "ended", "requested": "live"}
