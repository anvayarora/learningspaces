import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.models.assessment import AssessmentAttempt
from app.models.canvas import CanvasEvent
from app.models.classroom import ClassSession
from app.models.enums import MediaCleanupStatus, SessionStatus
from app.schemas.assessment import AttemptRead
from app.schemas.canvas import CanvasEventRead
from app.schemas.classroom import SessionRead
from app.services.assessments import AssessmentService
from app.services.media_cleanup import cleanup_session_media


@pytest.mark.parametrize(
    ("model", "schema", "field"),
    [
        (AssessmentAttempt, AttemptRead, "updated_at"),
        (ClassSession, SessionRead, "updated_at"),
        (CanvasEvent, CanvasEventRead, "created_at"),
    ],
)
def test_response_timestamp_is_required_and_persisted(model, schema, field):
    assert schema.model_fields[field].is_required()
    column = model.__table__.columns[field]
    assert column.nullable is False
    assert column.server_default is not None


@pytest.mark.asyncio
async def test_assessment_result_refreshes_attempt_before_serialization():
    now = datetime.now(UTC)
    attempt = SimpleNamespace(
        id=uuid.uuid4(),
        assessment_id=uuid.uuid4(),
        student_id=uuid.uuid4(),
        status="submitted",
        started_at=now,
        submitted_at=now,
        score=1.0,
        max_score=1.0,
        created_at=now,
        updated_at=now,
    )
    query_result = Mock()
    query_result.scalars.return_value.all.return_value = []
    session = SimpleNamespace(
        refresh=AsyncMock(), execute=AsyncMock(return_value=query_result)
    )

    result = await AssessmentService()._result(session, attempt=attempt)

    session.refresh.assert_awaited_once_with(attempt)
    assert result.attempt.updated_at == now


@pytest.mark.asyncio
async def test_media_cleanup_refreshes_session_after_persisting_status():
    class_session = SimpleNamespace(
        status=SessionStatus.ENDED,
        media_cleanup_status=MediaCleanupStatus.PENDING,
        media_cleanup_updated_at=None,
    )
    session = SimpleNamespace(commit=AsyncMock(), refresh=AsyncMock())
    video = SimpleNamespace(configured=False)

    cleaned = await cleanup_session_media(session, class_session, video)

    assert cleaned is True
    session.commit.assert_awaited_once()
    session.refresh.assert_awaited_once_with(class_session)
    assert class_session.media_cleanup_status == MediaCleanupStatus.COMPLETE
