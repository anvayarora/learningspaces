"""Validation of knowledge document scope targets.

Kept free of database access so the negative combinations can be unit tested
without PostgreSQL. The service applies the authorised lookup after this check.
"""

from __future__ import annotations

import uuid

from app.core.errors import ValidationFailed
from app.models.enums import KnowledgeScope


def validate_scope_targets(
    *,
    scope: KnowledgeScope,
    classroom_id: uuid.UUID | None,
    student_id: uuid.UUID | None,
) -> None:
    """Reject invalid scope/target combinations before any file is written.

    - A classroom document needs a classroom and no student.
    - A student document needs a student and no classroom.
    """
    if scope == KnowledgeScope.CLASSROOM:
        if classroom_id is None:
            raise ValidationFailed("A classroom-scoped document needs a classroom.")
        if student_id is not None:
            raise ValidationFailed(
                "A classroom-scoped document cannot also target a student."
            )
        return
    if scope == KnowledgeScope.STUDENT:
        if student_id is None:
            raise ValidationFailed("A student-scoped document needs a student.")
        if classroom_id is not None:
            raise ValidationFailed(
                "A student-scoped document cannot also target a classroom."
            )
        return
    raise ValidationFailed("The document scope is not supported.")
