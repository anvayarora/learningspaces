from __future__ import annotations

import uuid

import pytest
from starlette.websockets import WebSocketDisconnect


def test_classroom_socket_rejects_missing_token(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/v1/ws/classrooms/{uuid.uuid4()}"):
            pass


def test_classroom_socket_rejects_invalid_token(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/v1/ws/classrooms/{uuid.uuid4()}?token=not-a-jwt"):
            pass


def test_canvas_socket_rejects_invalid_token(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/v1/ws/canvases/{uuid.uuid4()}?token=not-a-jwt"):
            pass
