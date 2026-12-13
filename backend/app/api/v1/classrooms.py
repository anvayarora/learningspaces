"""Classroom, membership and class session routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select

from app.api.deps import (
    CurrentUser,
    SessionDep,
    get_video_service,
    require_staff,
)
from app.core.errors import Conflict, NotFound, ProviderUnavailable
from app.models.classroom import ClassSession
from app.models.enums import ClassroomStatus, MediaCleanupStatus, SessionStatus
from app.models.user import User
from app.schemas.classroom import (
    ClassroomCreate,
    ClassroomJoinResponse,
    ClassroomMemberRead,
    ClassroomRead,
    ClassroomUpdate,
    SessionCreate,
    SessionRead,
    StudentEnrolment,
    TeacherAssignment,
)
from app.schemas.video import VideoTokenResponse
from app.services.access import (
    require_classroom_manager,
    resolve_classroom_access,
)
from app.services.classrooms import ClassroomService
from app.services.media_cleanup import cleanup_session_media
from app.services.realtime import classroom_connections
from app.services.video import VideoService

router = APIRouter(prefix="/classrooms", tags=["classrooms"])
service = ClassroomService()

# A token response must never be stored by a browser or an intermediary.
NO_STORE_HEADERS = {"Cache-Control": "no-store", "Pragma": "no-cache"}


@router.post("", response_model=ClassroomRead, status_code=status.HTTP_201_CREATED)
async def create_classroom(
    payload: ClassroomCreate,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> ClassroomRead:
    classroom = await service.create(session, actor=actor, payload=payload)
    return ClassroomRead.model_validate(classroom)


@router.get("", response_model=list[ClassroomRead])
async def list_classrooms(session: SessionDep, user: CurrentUser) -> list[ClassroomRead]:
    classrooms = await service.list_for_user(session, user=user)
    return [ClassroomRead.model_validate(classroom) for classroom in classrooms]


@router.get("/{classroom_id}", response_model=ClassroomRead)
async def get_classroom(
    classroom_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> ClassroomRead:
    access = await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
    return ClassroomRead.model_validate(access.classroom)


@router.patch("/{classroom_id}", response_model=ClassroomRead)
async def update_classroom(
    classroom_id: uuid.UUID,
    payload: ClassroomUpdate,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> ClassroomRead:
    access = await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    classroom = await service.update(session, classroom=access.classroom, payload=payload)
    return ClassroomRead.model_validate(classroom)


@router.get("/{classroom_id}/members", response_model=list[ClassroomMemberRead])
async def list_members(
    classroom_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> list[ClassroomMemberRead]:
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    members = await service.list_members(session, classroom_id=classroom_id)
    return [ClassroomMemberRead.model_validate(member) for member in members]


@router.post("/{classroom_id}/teachers", response_model=ClassroomMemberRead)
async def assign_teacher(
    classroom_id: uuid.UUID,
    payload: TeacherAssignment,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> ClassroomMemberRead:
    access = await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    member = await service.add_teacher(session, access=access, user_id=payload.user_id)
    return ClassroomMemberRead.model_validate(member)


@router.post("/{classroom_id}/students", response_model=ClassroomMemberRead)
async def enrol_student(
    classroom_id: uuid.UUID,
    payload: StudentEnrolment,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> ClassroomMemberRead:
    access = await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    member = await service.enrol_student(session, access=access, user_id=payload.user_id)
    return ClassroomMemberRead.model_validate(member)


@router.post(
    "/{classroom_id}/sessions",
    response_model=SessionRead,
    status_code=status.HTTP_201_CREATED,
)
async def schedule_session(
    classroom_id: uuid.UUID,
    payload: SessionCreate,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> SessionRead:
    access = await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    class_session = await service.schedule_session(
        session, access=access, payload=payload, actor=actor
    )
    return SessionRead.model_validate(class_session)


@router.get("/{classroom_id}/sessions", response_model=list[SessionRead])
async def list_sessions(
    classroom_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> list[SessionRead]:
    await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
    sessions = await service.list_sessions(session, classroom_id=classroom_id)
    return [SessionRead.model_validate(item) for item in sessions]


@router.post("/{classroom_id}/sessions/{session_id}/start", response_model=SessionRead)
async def start_session(
    classroom_id: uuid.UUID,
    session_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> SessionRead:
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    class_session = await service.start_session(
        session, classroom_id=classroom_id, session_id=session_id
    )
    await classroom_connections.broadcast(
        f"classroom:{classroom_id}",
        {
            "type": "classroom.session_started",
            "classroom_id": str(classroom_id),
            "session_id": str(class_session.id),
            "title": class_session.title,
        },
    )
    return SessionRead.model_validate(class_session)


@router.post("/{classroom_id}/sessions/{session_id}/end", response_model=SessionRead)
async def end_session(
    classroom_id: uuid.UUID,
    session_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
    video: VideoService = Depends(get_video_service),
) -> SessionRead:
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    class_session = await service.end_session(
        session, classroom_id=classroom_id, session_id=session_id
    )
    # The database state is already "ended", so new tokens cannot be issued.
    # Cleanup is persisted and retried; a provider failure is reported in the
    # response instead of being presented as a successful media termination.
    await cleanup_session_media(session, class_session, video)
    await classroom_connections.broadcast(
        f"classroom:{classroom_id}",
        {
            "type": "classroom.session_ended",
            "classroom_id": str(classroom_id),
            "session_id": str(class_session.id),
            "media_cleanup_status": class_session.media_cleanup_status,
        },
    )
    return SessionRead.model_validate(class_session)


@router.post(
    "/{classroom_id}/sessions/{session_id}/media-cleanup",
    response_model=SessionRead,
)
async def retry_media_cleanup(
    classroom_id: uuid.UUID,
    session_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
    video: VideoService = Depends(get_video_service),
) -> SessionRead:
    """Authorised, idempotent retry for a failed LiveKit room cleanup."""
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    class_session = await service.get_session(
        session, classroom_id=classroom_id, session_id=session_id
    )
    if class_session.status != SessionStatus.ENDED:
        raise Conflict("Media cleanup is only available for an ended session.")
    if class_session.media_cleanup_status != MediaCleanupStatus.COMPLETE:
        await cleanup_session_media(session, class_session, video, max_attempts=1)
    return SessionRead.model_validate(class_session)


@router.post("/{classroom_id}/sessions/{session_id}/cancel", response_model=SessionRead)
async def cancel_session(
    classroom_id: uuid.UUID,
    session_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> SessionRead:
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    class_session = await service.cancel_session(
        session, classroom_id=classroom_id, session_id=session_id
    )
    return SessionRead.model_validate(class_session)


@router.post("/{classroom_id}/join", response_model=ClassroomJoinResponse)
async def join_classroom(
    classroom_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    response: Response,
    video: VideoService = Depends(get_video_service),
) -> ClassroomJoinResponse:
    response.headers.update(NO_STORE_HEADERS)
    access = await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
    if access.classroom.status == ClassroomStatus.ARCHIVED:
        raise ProviderUnavailable("This classroom is archived.")

    class_session = await _current_session(session, classroom_id)
    payload: dict | None = None
    if class_session is not None and class_session.status == SessionStatus.LIVE:
        if video.configured:
            token = video.create_room_token(
                user=user,
                room=class_session.livekit_room_name,
                role=access.effective_role,
            )
            await service.record_issued_identity(
                session, class_session=class_session, identity=token.identity
            )
            payload = {
                "url": token.url,
                "token": token.token,
                "room": token.room,
                "identity": token.identity,
                "expires_in": token.expires_in,
            }
        else:
            payload = {
                "available": False,
                "reason": "Video is not configured for this environment.",
            }

    return ClassroomJoinResponse(
        classroom=ClassroomRead.model_validate(access.classroom),
        session=SessionRead.model_validate(class_session) if class_session else None,
        websocket_path=f"/api/v1/ws/classrooms/{classroom_id}",
        video_available=bool(
            class_session and class_session.status == SessionStatus.LIVE and video.configured
        ),
        video=payload,
    )


@router.get(
    "/{classroom_id}/sessions/{session_id}/video-token",
    response_model=VideoTokenResponse,
)
async def video_token(
    classroom_id: uuid.UUID,
    session_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    response: Response,
    video: VideoService = Depends(get_video_service),
) -> VideoTokenResponse:
    response.headers.update(NO_STORE_HEADERS)
    access = await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
    class_session = await service.get_session(
        session, classroom_id=classroom_id, session_id=session_id
    )
    if class_session.status != SessionStatus.LIVE:
        raise NotFound("No live session is available for this classroom.")
    if not video.configured:
        raise ProviderUnavailable(
            "Video is not configured yet. Set LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET."
        )
    token = video.create_room_token(
        user=user,
        room=class_session.livekit_room_name,
        role=access.effective_role,
    )
    await service.record_issued_identity(
        session, class_session=class_session, identity=token.identity
    )
    return VideoTokenResponse(
        url=token.url,
        room=token.room,
        token=token.token,
        identity=token.identity,
        role=token.role,
        expires_in=token.expires_in,
        session_id=class_session.id,
    )


async def _current_session(session, classroom_id: uuid.UUID) -> ClassSession | None:
    live = await session.execute(
        select(ClassSession)
        .where(
            ClassSession.classroom_id == classroom_id,
            ClassSession.status == SessionStatus.LIVE,
        )
        .limit(1)
    )
    found = live.scalar_one_or_none()
    if found is None:
        return await service.latest_session(session, classroom_id=classroom_id)
    # Lock the session while its token is issued. `end` waits for this row lock,
    # so a token is either issued before termination begins or not at all.
    return await service.get_session(
        session, classroom_id=classroom_id, session_id=found.id
    )
