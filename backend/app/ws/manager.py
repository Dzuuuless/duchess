from __future__ import annotations
import asyncio
import json
from typing import Dict, Set
from fastapi import WebSocket


class WSManager:
    def __init__(self) -> None:
        self.rooms: Dict[str, Set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, game_id: str, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self.rooms.setdefault(game_id, set()).add(ws)

    async def disconnect(self, game_id: str, ws: WebSocket) -> None:
        async with self._lock:
            conns = self.rooms.get(game_id)
            if not conns:
                return
            conns.discard(ws)
            if not conns:
                self.rooms.pop(game_id, None)

    async def broadcast(self, game_id: str, message: dict) -> None:
        payload = json.dumps(message, default=str)
        async with self._lock:
            conns = list(self.rooms.get(game_id, set()))
        stale = []
        for ws in conns:
            try:
                await ws.send_text(payload)
            except Exception:
                stale.append(ws)
        for ws in stale:
            await self.disconnect(game_id, ws)


ws_manager = WSManager()
