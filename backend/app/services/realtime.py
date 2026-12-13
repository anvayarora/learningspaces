"""In-process realtime rooms for classroom and canvas WebSockets.

Single-worker P0 only. Redis pub/sub fan-out is scaffolded for multi-instance
deployments and is documented as pending in docs/P0_PROGRESS.md.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self) -> None:
        self._rooms: dict[str, dict[WebSocket, str]] = defaultdict(dict)
        self._lock = asyncio.Lock()

    async def connect(self, room: str, websocket: WebSocket, user_id: str) -> None:
        async with self._lock:
            self._rooms[room][websocket] = user_id

    async def disconnect(self, room: str, websocket: WebSocket) -> None:
        async with self._lock:
            self._rooms[room].pop(websocket, None)
            if not self._rooms[room]:
                self._rooms.pop(room, None)

    def participants(self, room: str) -> list[str]:
        return list(self._rooms.get(room, {}).values())

    async def broadcast(self, room: str, message: dict[str, Any]) -> None:
        connections = list(self._rooms.get(room, {}).items())
        stale: list[WebSocket] = []
        for websocket, _ in connections:
            try:
                await websocket.send_json(message)
            except Exception:
                stale.append(websocket)
        for websocket in stale:
            await self.disconnect(room, websocket)

    async def send_to_user(self, room: str, user_id: str, message: dict[str, Any]) -> None:
        for websocket, owner in list(self._rooms.get(room, {}).items()):
            if owner == user_id:
                try:
                    await websocket.send_json(message)
                except Exception:
                    await self.disconnect(room, websocket)

    async def close_all(self) -> None:
        for room in list(self._rooms):
            for websocket in list(self._rooms[room]):
                try:
                    await websocket.close()
                except Exception:
                    pass
        self._rooms.clear()


classroom_connections = ConnectionManager()
canvas_connections = ConnectionManager()
