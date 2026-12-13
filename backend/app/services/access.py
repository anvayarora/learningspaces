"""Tenant and classroom authorisation helpers.

Every classroom-scoped route must call these helpers. Cross-tenant lookups
return 404 so the API does not reveal that a resource exists.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.models.classroom import Classroom, ClassroomMember
from app.models.enums import MemberRole, MemberStatus, UserRole
from app.models.user import User


def is_org_admin(user: User) -> bool:
    return user.role == UserRole.ADMIN


@dataclass(frozen=True)
class ClassroomAccess:
    classroom: Classroom
    membership: ClassroomMember | None
    effective_role: str  # admin | teacher | student

    @property
    def can_manage(self) -> bool:
        return self.effective_role in (UserRole.ADMIN, UserRole.TEACHER)

    @property
    def is_student(self) -> bool:
        return self.effective_role == UserRole.STUDENT


async def get_classroom_in_tenant(
    session: AsyncSession, *, user: User, classroom_id: uuid.UUID
) -> Classroom:
    classroom = await session.get(Classroom, classroom_id)
    if classroom is None or classroom.organisation_id != user.organisation_id:
        raise NotFound("Classroom was not found.")
    return classroom


async def resolve_classroom_access(
    session: AsyncSession, *, user: User, classroom_id: uuid.UUID
) -> ClassroomAccess:
    classroom = await get_classroom_in_tenant(session, user=user, classroom_id=classroom_id)

    membership = (
        await session.execute(
            select(ClassroomMember).where(
                ClassroomMember.classroom_id == classroom_id,
                ClassroomMember.user_id == user.id,
                ClassroomMember.status == MemberStatus.ACTIVE,
            )
        )
    ).scalar_one_or_none()

    if is_org_admin(user):
        return ClassroomAccess(
            classroom=classroom, membership=membership, effective_role=UserRole.ADMIN
        )
    if membership is None:
        raise PermissionDenied("You are not a member of this classroom.")
    return ClassroomAccess(
        classroom=classroom, membership=membership, effective_role=membership.role
    )


async def require_classroom_manager(
    session: AsyncSession, *, user: User, classroom_id: uuid.UUID
) -> ClassroomAccess:
    access = await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
    if not access.can_manage:
        raise PermissionDenied("Only teachers of this classroom can perform this action.")
    return access


async def require_classroom_student(
    session: AsyncSession, *, user: User, classroom_id: uuid.UUID
) -> ClassroomAccess:
    access = await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
    if access.effective_role not in (UserRole.STUDENT, UserRole.ADMIN):
        raise PermissionDenied("Only enrolled students can perform this action.")
    return access


async def require_student_relationship(
    session: AsyncSession, *, user: User, student_id: uuid.UUID
) -> User:
    """Authorise a staff member to act on a student's personal material.

    The student must be in the same organisation. An admin may target any
    student in the organisation; a teacher must share an active classroom with
    the student. A student from another organisation returns 404.
    """
    student = await session.get(User, student_id)
    if student is None or student.organisation_id != user.organisation_id:
        raise NotFound("Student was not found.")
    if student.role != UserRole.STUDENT:
        raise PermissionDenied("The target account is not a student.")
    if is_org_admin(user):
        return student

    teacher_classrooms = select(ClassroomMember.classroom_id).where(
        ClassroomMember.user_id == user.id,
        ClassroomMember.status == MemberStatus.ACTIVE,
        ClassroomMember.role == MemberRole.TEACHER,
    )
    shared = (
        await session.execute(
            select(ClassroomMember.id).where(
                ClassroomMember.user_id == student_id,
                ClassroomMember.status == MemberStatus.ACTIVE,
                ClassroomMember.classroom_id.in_(teacher_classrooms),
            )
        )
    ).first()
    if shared is None:
        raise PermissionDenied("You do not share a classroom with this student.")
    return student
