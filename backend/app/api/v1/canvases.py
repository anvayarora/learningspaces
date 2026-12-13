"""Canvas REST routes. Live stroke events also travel over WebSocket."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, status

from app.api.deps import CurrentUser, SessionDep
from app.core.errors import PermissionDenied
from app.models.enums import CanvasType
from app.schemas.canvas import (
    CanvasCreate,
    CanvasEventCreate,
    CanvasEventRead,
    CanvasEventsPage,
    CanvasRead,
    CanvasSnapshotWrite,
)
from app.services.canvas import CanvasService
from app.services.realtime import canvas_connections

router = APIRouter(prefix="/canvases", tags=["canvases"])
service = CanvasService()


def canvas_room(canvas_id: uuid.UUID) -> str:
    return f"canvas:{canvas_id}"


@router.post("", response_model=CanvasRead, status_code=status.HTTP_201_CREATED)
async def create_canvas(
    payload: CanvasCreate, session: SessionDep, user: CurrentUser
) -> CanvasRead:
    canvas = await service.create(session, user=user, payload=payload)
    return CanvasRead.model_validate(canvas)


@router.get("/{canvas_id}", response_model=CanvasRead)
async def get_canvas(canvas_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> CanvasRead:
    canvas = await service.get(session, canvas_id)
    canvas, _ = await service.authorise(session, user=user, canvas=canvas)
    return CanvasRead.model_validate(canvas)


@router.get("/{canvas_id}/events", response_model=CanvasEventsPage)
async def canvas_events(
    canvas_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=1000),
) -> CanvasEventsPage:
    canvas = await service.get(session, canvas_id)
    canvas, _ = await service.authorise(session, user=user, canvas=canvas)
    events = await service.list_events(
        session, canvas_id=canvas.id, after_seq=after_seq, limit=limit
    )
    return CanvasEventsPage(
        canvas=CanvasRead.model_validate(canvas),
        events=[CanvasEventRead.model_validate(event) for event in events],
        latest_seq=max((event.seq for event in events), default=after_seq),
    )


@router.post(
    "/{canvas_id}/events",
    response_model=CanvasEventRead,
    status_code=status.HTTP_201_CREATED,
)
async def append_event(
    canvas_id: uuid.UUID,
    payload: CanvasEventCreate,
    session: SessionDep,
    user: CurrentUser,
) -> CanvasEventRead:
    canvas = await service.get(session, canvas_id)
    canvas, _ = await service.authorise(session, user=user, canvas=canvas)
    event = await service.append_event(
        session,
        canvas=canvas,
        actor=user,
        event_type=payload.event_type,
        payload=payload.payload,
        client_event_id=payload.client_event_id,
    )
    await canvas_connections.broadcast(
        canvas_room(canvas.id),
        {
            "type": "canvas.event",
            "canvas_id": str(canvas.id),
            "seq": event.seq,
            "event_type": event.event_type,
            "client_event_id": event.client_event_id,
            "payload": event.payload,
            "actor_id": str(event.actor_id),
        },
    )
    return CanvasEventRead.model_validate(event)


@router.put("/{canvas_id}/snapshot", response_model=CanvasRead)
async def save_snapshot(
    canvas_id: uuid.UUID,
    payload: CanvasSnapshotWrite,
    session: SessionDep,
    user: CurrentUser,
) -> CanvasRead:
    canvas = await service.get(session, canvas_id)
    canvas, access = await service.authorise(session, user=user, canvas=canvas)
    if canvas.type == CanvasType.SHARED and not (access and access.can_manage):
        raise PermissionDenied("Only teachers can replace a shared canvas snapshot.")
    if canvas.type == CanvasType.INDIVIDUAL and canvas.owner_id != user.id:
        raise PermissionDenied("This canvas belongs to another student.")
    canvas = await service.save_snapshot(
        session, canvas=canvas, version=payload.version, snapshot=payload.snapshot
    )
    return CanvasRead.model_validate(canvas)


@router.post("/{canvas_id}/lock", response_model=CanvasRead)
async def lock_canvas(
    canvas_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    locked: bool = Query(default=True),
) -> CanvasRead:
    canvas = await service.get(session, canvas_id)
    canvas, access = await service.authorise(session, user=user, canvas=canvas)
    if canvas.type == CanvasType.INDIVIDUAL:
        if canvas.owner_id != user.id:
            raise PermissionDenied("This canvas belongs to another student.")
    elif not (access and access.can_manage):
        raise PermissionDenied("Only teachers can lock a shared canvas.")
    canvas = await service.set_locked(session, canvas=canvas, locked=locked)
    return CanvasRead.model_validate(canvas)
