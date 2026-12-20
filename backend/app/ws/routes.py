from __future__ import annotations
import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from app.ws.manager import ws_manager

router = APIRouter()


@router.websocket("/ws/games/{game_id}")
async def game_ws(websocket: WebSocket, game_id: str):
    # NOTE: For MVP we don't strictly validate initData on WS (it is validated on REST actions).
    # The WS only receives public game state updates; moves still go through REST with auth.
    await ws_manager.connect(game_id, websocket)
    try:
        # Send hello
        await websocket.send_text(json.dumps({"type": "hello", "game_id": game_id}))
        while True:
            # Keep alive; client may send pings
            msg = await websocket.receive_text()
            # Echo ping/presence
            try:
                data = json.loads(msg)
            except Exception:
                data = {"type": "raw", "data": msg}
            if data.get("type") == "ping":
                await websocket.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        pass
    finally:
        await ws_manager.disconnect(game_id, websocket)
