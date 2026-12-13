"""Classroom lifecycle, membership and session management."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, PermissionDenied
from app.models.classroom import Classroom, ClassroomMember, ClassSession
from app.models.enums import (
    ClassroomStatus,
    MediaCleanupStatus,
    MemberRole,
    MemberStatus,
    SessionStatus,
    UserRole,
)
from app.models.user import User
from app.schemas.classroom import ClassroomCreate, ClassroomUpdate, SessionCreate
from app.services.access import ClassroomAccess
from app.services.session_state import assert_transition

_JOIN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class ClassroomService:
    async def _new_join_code(self, session: AsyncSession) -> str:
        for _ in range(10):
            code = "".join(secrets.choice(_JOIN_ALPHABET) for _ in range(6))
            exists = (
                await session.execute(select(Classroom.id).where(Classroom.join_code == code))
            ).scalar_one_or_none()
            if exists is None:
                return code
        raise Conflict("Could not allocate a classroom join code.")

    async def create(
        self, session: AsyncSession, *, actor: User, payload: ClassroomCreate
    ) -> Classroom:
        classroom = Classroom(
            organisation_id=actor.organisation_id,
            name=payload.name.strip(),
            subject=payload.subject,
            description=payload.description,
            join_code=await self._new_join_code(session),
            created_by_id=actor.id,
        )
        session.add(classroom)
        await session.flush()
        # The creating teacher is assigned to the classroom automatically.
        if actor.role == UserRole.TEACHER:
            session.add(
                ClassroomMember(
                    classroom_id=classroom.id,
                    user_id=actor.id,
                    role=MemberRole.TEACHER,
                    status=MemberStatus.ACTIVE,
                )
            )
        await session.commit()
        await session.refresh(classroom)
        return classroom

    async def get(self, session: AsyncSession, classroom_id: uuid.UUID) -> Classroom:
        classroom = await session.get(Classroom, classroom_id)
        if classroom is None:
            raise NotFound("Classroom was not found.")
        return classroom

    async def list_for_user(self, session: AsyncSession, *, user: User) -> list[Classroom]:
        query = select(Classroom).where(Classroom.organisation_id == user.organisation_id)
        if user.role != UserRole.ADMIN:
            query = query.join(
                ClassroomMember,
                (ClassroomMember.classroom_id == Classroom.id)
                & (ClassroomMember.user_id == user.id)
                & (ClassroomMember.status == MemberStatus.ACTIVE),
            )
        query = query.order_by(Classroom.created_at.desc())
        return list((await session.execute(query)).scalars().all())

    async def update(
        self, session: AsyncSession, *, classroom: Classroom, payload: ClassroomUpdate
    ) -> Classroom:
        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(classroom, field, value)
        await session.commit()
        await session.refresh(classroom)
        return classroom

    async def _membership(
        self, session: AsyncSession, *, classroom_id: uuid.UUID, user_id: uuid.UUID
    ) -> ClassroomMember | None:
        return (
            await session.execute(
                select(ClassroomMember).where(
                    ClassroomMember.classroom_id == classroom_id,
                    ClassroomMember.user_id == user_id,
                )
            )
        ).scalar_one_or_none()

    async def _get_tenant_user(
        self, session: AsyncSession, *, organisation_id: uuid.UUID, user_id: uuid.UUID
    ) -> User:
        user = await session.get(User, user_id)
        if user is None or user.organisation_id != organisation_id:
            raise NotFound("User was not found in this organisation.")
        return user

    async def add_teacher(
        self,
        session: AsyncSession,
        *,
        access: ClassroomAccess,
        user_id: uuid.UUID,
    ) -> ClassroomMember:
        target = await self._get_tenant_user(
            session, organisation_id=access.classroom.organisation_id, user_id=user_id
        )
        if target.role == UserRole.STUDENT:
            raise PermissionDenied("A student cannot be assigned as a teacher.")

        membership = await self._membership(
            session, classroom_id=access.classroom.id, user_id=target.id
        )
        if membership is None:
            membership = ClassroomMember(
                classroom_id=access.classroom.id,
                user_id=target.id,
                role=MemberRole.TEACHER,
                status=MemberStatus.ACTIVE,
            )
            session.add(membership)
        else:
            membership.role = MemberRole.TEACHER
            membership.status = MemberStatus.ACTIVE
        await session.commit()
        await session.refresh(membership)
        return membership

    async def enrol_student(
        self,
        session: AsyncSession,
        *,
        access: ClassroomAccess,
        user_id: uuid.UUID,
    ) -> ClassroomMember:
        target = await self._get_tenant_user(
            session, organisation_id=access.classroom.organisation_id, user_id=user_id
        )
        if target.role != UserRole.STUDENT:
            raise PermissionDenied("Only student accounts can be enrolled.")

        membership = await self._membership(
            session, classroom_id=access.classroom.id, user_id=target.id
        )
        if membership is None:
            membership = ClassroomMember(
                classroom_id=access.classroom.id,
                user_id=target.id,
                role=MemberRole.STUDENT,
                status=MemberStatus.ACTIVE,
            )
            session.add(membership)
        else:
            membership.role = MemberRole.STUDENT
            membership.status = MemberStatus.ACTIVE
        await session.commit()
        await session.refresh(membership)
        return membership

    async def list_members(
        self, session: AsyncSession, *, classroom_id: uuid.UUID
    ) -> list[ClassroomMember]:
        return list(
            (
                await session.execute(
                    select(ClassroomMember)
                    .where(
                        ClassroomMember.classroom_id == classroom_id,
                        ClassroomMember.status == MemberStatus.ACTIVE,
                    )
                    .order_by(ClassroomMember.created_at)
                )
            )
            .scalars()
            .all()
        )

    async def schedule_session(
        self,
        session: AsyncSession,
        *,
        access: ClassroomAccess,
        payload: SessionCreate,
        actor: User,
    ) -> ClassSession:
        if access.classroom.status != ClassroomStatus.ACTIVE:
            raise Conflict("Archived classrooms cannot be scheduled.")
        class_session = ClassSession(
            classroom_id=access.classroom.id,
            status=SessionStatus.SCHEDULED,
            title=payload.title,
            scheduled_start=payload.scheduled_start,
            scheduled_end=payload.scheduled_end,
            livekit_room_name=f"ls-{access.classroom.id.hex[:8]}-{secrets.token_hex(6)}",
            created_by_id=actor.id,
        )
        session.add(class_session)
        await session.commit()
        await session.refresh(class_session)
        return class_session

    async def list_sessions(
        self, session: AsyncSession, *, classroom_id: uuid.UUID
    ) -> list[ClassSession]:
        return list(
            (
                await session.execute(
                    select(ClassSession)
                    .where(ClassSession.classroom_id == classroom_id)
                    .order_by(ClassSession.created_at.desc())
                )
            )
            .scalars()
            .all()
        )

    async def get_session(
        self, session: AsyncSession, *, classroom_id: uuid.UUID, session_id: uuid.UUID
    ) -> ClassSession:
        class_session = await session.get(ClassSession, session_id, with_for_update=True)
        if class_session is None or class_session.classroom_id != classroom_id:
            raise NotFound("Class session was not found.")
        return class_session

    async def latest_session(
        self, session: AsyncSession, *, classroom_id: uuid.UUID
    ) -> ClassSession | None:
        return (
            await session.execute(
                select(ClassSession)
                .where(ClassSession.classroom_id == classroom_id)
                .order_by(ClassSession.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    async def start_session(
        self,
        session: AsyncSession,
        *,
        classroom_id: uuid.UUID,
        session_id: uuid.UUID,
    ) -> ClassSession:
        existing = await self.get_session(
            session, classroom_id=classroom_id, session_id=session_id
        )
        assert_transition(existing.status, SessionStatus.LIVE)

        # Serialise concurrent starts by locking the parent classroom row. The
        # partial unique index is the final guard if two transactions still
        # reach the insert/update at the same time.
        await session.execute(
            select(Classroom.id).where(Classroom.id == classroom_id).with_for_update()
        )
        class_session = await self.get_session(
            session, classroom_id=classroom_id, session_id=session_id
        )
        assert_transition(class_session.status, SessionStatus.LIVE)

        live_count = (
            await session.execute(
                select(func.count(ClassSession.id)).where(
                    ClassSession.classroom_id == classroom_id,
                    ClassSession.status == SessionStatus.LIVE,
                )
            )
        ).scalar_one()
        if live_count:
            await session.rollback()
            raise Conflict("Another session is already live for this classroom.")

        class_session.status = SessionStatus.LIVE
        class_session.started_at = datetime.now(UTC)
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise Conflict(
                "Another session is already live for this classroom."
            ) from exc
        await session.refresh(class_session)
        return class_session

    async def end_session(
        self,
        session: AsyncSession,
        *,
        classroom_id: uuid.UUID,
        session_id: uuid.UUID,
    ) -> ClassSession:
        class_session = await self.get_session(
            session, classroom_id=classroom_id, session_id=session_id
        )
        if class_session.status == SessionStatus.ENDED:
            # Idempotent: a repeated end request only retries media cleanup.
            return class_session
        assert_transition(class_session.status, SessionStatus.ENDED)
        class_session.status = SessionStatus.ENDED
        class_session.ended_at = datetime.now(UTC)
        # Persist first so token issuance stops before the provider call.
        class_session.media_cleanup_status = MediaCleanupStatus.PENDING
        class_session.media_cleanup_attempts = 0
        class_session.media_cleanup_updated_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(class_session)
        return class_session

    async def record_issued_identity(
        self,
        session: AsyncSession,
        *,
        class_session: ClassSession,
        identity: str,
    ) -> None:
        """Remember token recipients so their tokens can be revoked at end."""
        identities = list(class_session.media_issued_identities or [])
        if identity in identities:
            return
        class_session.media_issued_identities = [*identities, identity]
        await session.commit()

    async def cancel_session(
        self,
        session: AsyncSession,
        *,
        classroom_id: uuid.UUID,
        session_id: uuid.UUID,
    ) -> ClassSession:
        class_session = await self.get_session(
            session, classroom_id=classroom_id, session_id=session_id
        )
        assert_transition(class_session.status, SessionStatus.CANCELLED)
        class_session.status = SessionStatus.CANCELLED
        await session.commit()
        await session.refresh(class_session)
        return class_session
