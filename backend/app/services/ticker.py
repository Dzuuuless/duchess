from __future__ import annotations
import asyncio
from datetime import datetime, timezone
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Game
from app.services.game_service import apply_elapsed_time, finish_game, utcnow
from app.core.config import settings
from app.ws.manager import ws_manager


async def _tick_game_by_policy(game: Game) -> tuple[bool, str | None, str | None]:
    """Apply elapsed time depending on leave policy and presence (same rules as heartbeat)."""
    if not game.last_move_at or game.status != "active":
        return False, None, None
    policy = settings.clock_leave_policy_classic

    # Blitz always ticks
    if game.time_control == "blitz" or policy == "always_tick":
        return await apply_elapsed_time(game)

    white_here = game.white_left_at is None
    black_here = game.black_left_at is None

    if policy == "pause_on_any_leave":
        if not (white_here and black_here):
            game.last_move_at = utcnow()
            return False, None, None
        return await apply_elapsed_time(game)

    # one_left_ticks (default): if both away pause, else tick
    if not white_here and not black_here:
        game.last_move_at = utcnow()
        return False, None, None
    return await apply_elapsed_time(game)


async def clock_ticker_loop():
    """Background loop: checks active games for flags and broadcasts clock ticks."""
    while True:
        try:
            async with SessionLocal() as db:
                res = await db.execute(select(Game).where(Game.status == "active"))
                games = res.scalars().all()
                for game in games:
                    if not game.last_move_at:
                        continue
                    before_white = game.white_time_ms
                    before_black = game.black_time_ms
                    flagged, result, reason = await _tick_game_by_policy(game)
                    if flagged and result and reason:
                        await finish_game(db, game, result, reason)
                        await db.commit()
                        await ws_manager.broadcast(str(game.id), {
                            "type": "game_over",
                            "game_id": str(game.id),
                            "result": result,
                            "reason": reason,
                            "fen": game.fen,
                        })
                        continue
                    if game.white_time_ms != before_white or game.black_time_ms != before_black:
                        await ws_manager.broadcast(str(game.id), {
                            "type": "clock",
                            "game_id": str(game.id),
                            "white_time_ms": game.white_time_ms,
                            "black_time_ms": game.black_time_ms,
                            "turn": game.turn,
                        })
                await db.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            # Never crash the loop in MVP
            pass
        await asyncio.sleep(1)
