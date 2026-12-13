from __future__ import annotations

import uuid

import pytest

from app.core.errors import ValidationFailed
from app.models.enums import KnowledgeScope
from app.services.knowledge_scope import validate_scope_targets


def test_classroom_scope_needs_only_a_classroom():
    classroom_id = uuid.uuid4()
    validate_scope_targets(
        scope=KnowledgeScope.CLASSROOM, classroom_id=classroom_id, student_id=None
    )
    with pytest.raises(ValidationFailed):
        validate_scope_targets(
            scope=KnowledgeScope.CLASSROOM, classroom_id=None, student_id=None
        )
    with pytest.raises(ValidationFailed):
        validate_scope_targets(
            scope=KnowledgeScope.CLASSROOM,
            classroom_id=classroom_id,
            student_id=uuid.uuid4(),
        )


def test_student_scope_needs_only_a_student():
    student_id = uuid.uuid4()
    validate_scope_targets(
        scope=KnowledgeScope.STUDENT, classroom_id=None, student_id=student_id
    )
    with pytest.raises(ValidationFailed):
        validate_scope_targets(
            scope=KnowledgeScope.STUDENT, classroom_id=None, student_id=None
        )
    with pytest.raises(ValidationFailed):
        validate_scope_targets(
            scope=KnowledgeScope.STUDENT,
            classroom_id=uuid.uuid4(),
            student_id=student_id,
        )
