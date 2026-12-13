"""WebSocket endpoints for classroom presence and live canvas strokes.

Authentication uses a short-lived JWT in the query string because browser
WebSocket clients cannot set an Authorization header. Membership is checked
before the socket is accepted.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import user_from_token
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import SessionFactory
from app.services.access import resolve_classroom_access
from app.services.canvas import CanvasService
from app.services.realtime import canvas_connections, classroom_connections

logger = logging.getLogger(__name__)

router = APIRouter(tags=["realtime"])
canvas_service = CanvasService()

POLICY_VIOLATION = 1008


async def _authenticate(websocket: WebSocket):
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=POLICY_VIOLATION)
        return None
    settings = get_settings()
    try:
        async with SessionFactory() as session:
            return await user_from_token(session, settings, token)
    except AppError:
        await websocket.close(code=POLICY_VIOLATION)
        return None


@router.websocket("/ws/classrooms/{classroom_id}")
async def classroom_socket(websocket: WebSocket, classroom_id: uuid.UUID) -> None:
    user = await _authenticate(websocket)
    if user is None:
        return

    try:
        async with SessionFactory() as session:
            await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
    except AppError:
        await websocket.close(code=POLICY_VIOLATION)
        return

    room = f"classroom:{classroom_id}"
    await websocket.accept()
    await classroom_connections.connect(room, websocket, str(user.id))
    await websocket.send_json(
        {
            "type": "classroom.connected",
            "classroom_id": str(classroom_id),
            "user_id": str(user.id),
            "role": user.role,
            "participants": classroom_connections.participants(room),
        }
    )
    await classroom_connections.broadcast(
        room,
        {
            "type": "classroom.participant_joined",
            "user_id": str(user.id),
            "participants": classroom_connections.participants(room),
        },
    )

    try:
        while True:
            message = await websocket.receive_json()
            message_type = message.get("type") if isinstance(message, dict) else None
            if message_type == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if message_type != "classroom.event":
                await websocket.send_json({"type": "error", "code": "unsupported_event"})
                continue
            # Realtime events are transient in P0. Durable learning events are
            # written by the REST endpoints.
            await classroom_connections.broadcast(
                room,
                {
                    "type": "classroom.event",
                    "event": message.get("event"),
                    "payload": message.get("payload"),
                    "user_id": str(user.id),
                },
            )
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("classroom websocket failed")
    finally:
        await classroom_connections.disconnect(room, websocket)
        await classroom_connections.broadcast(
            room,
            {
                "type": "classroom.participant_left",
                "user_id": str(user.id),
                "participants": classroom_connections.participants(room),
            },
        )


@router.websocket("/ws/canvases/{canvas_id}")
async def canvas_socket(websocket: WebSocket, canvas_id: uuid.UUID) -> None:
    user = await _authenticate(websocket)
    if user is None:
        return

    try:
        async with SessionFactory() as session:
            canvas = await canvas_service.get(session, canvas_id)
            canvas, access = await canvas_service.authorise(session, user=user, canvas=canvas)
            events = await canvas_service.list_events(
                session, canvas_id=canvas.id, after_seq=0, limit=500
            )
    except AppError:
        await websocket.close(code=POLICY_VIOLATION)
        return

    room = f"canvas:{canvas_id}"
    await websocket.accept()
    await canvas_connections.connect(room, websocket, str(user.id))
    await websocket.send_json(
        {
            "type": "canvas.connected",
            "canvas_id": str(canvas_id),
            "user_id": str(user.id),
            "role": access.effective_role if access else "student",
            "events": [
                {
                    "seq": event.seq,
                    "event_type": event.event_type,
                    "client_event_id": event.client_event_id,
                    "payload": event.payload,
                    "actor_id": str(event.actor_id),
                }
                for event in events
            ],
        }
    )

    try:
        while True:
            message = await websocket.receive_json()
            if not isinstance(message, dict):
                continue
            if message.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if message.get("type") != "canvas.event":
                await websocket.send_json({"type": "error", "code": "unsupported_event"})
                continue
            try:
                async with SessionFactory() as session:
                    canvas = await canvas_service.get(session, canvas_id)
                    canvas, _ = await canvas_service.authorise(session, user=user, canvas=canvas)
                    event = await canvas_service.append_event(
                        session,
                        canvas=canvas,
                        actor=user,
                        event_type=str(message.get("event_type", "")),
                        payload=message.get("payload"),
                        client_event_id=message.get("client_event_id"),
                    )
            except AppError as exc:
                await websocket.send_json(
                    {"type": "error", "code": exc.code, "message": exc.message}
                )
                continue
            except SQLAlchemyError:
                logger.exception("canvas websocket persistence failed")
                await websocket.send_json({"type": "error", "code": "persistence_failed"})
                continue

            await canvas_connections.broadcast(
                room,
                {
                    "type": "canvas.event",
                    "canvas_id": str(canvas_id),
                    "seq": event.seq,
                    "event_type": event.event_type,
                    "client_event_id": event.client_event_id,
                    "payload": event.payload,
                    "actor_id": str(event.actor_id),
                },
            )
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("canvas websocket failed")
    finally:
        await canvas_connections.disconnect(room, websocket)
