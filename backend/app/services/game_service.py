from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models import Game, Move, User
from app.services.chess_service import board_from_fen, apply_uci, outcome_from_flag


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_user_color(game: Game, telegram_id: int) -> Optional[str]:
    if game.white_id == telegram_id:
        return "white"
    if game.black_id == telegram_id:
        return "black"
    return None


def side_to_move_id(game: Game) -> Optional[int]:
    return game.white_id if game.turn == "white" else game.black_id


def is_blitz(game: Game) -> bool:
    return game.time_control == "blitz"


async def apply_elapsed_time(game: Game, now: Optional[datetime] = None) -> tuple[bool, Optional[str], Optional[str]]:
    """Apply elapsed time to the side whose clock is running.

    Returns (flagged, result, reason).
    Mutates game.white_time_ms/black_time_ms/last_move_at.
    """
    if game.status != "active" or not game.last_move_at:
        return False, None, None
    now = now or utcnow()
    elapsed_ms = int((now - game.last_move_at).total_seconds() * 1000)
    if elapsed_ms <= 0:
        return False, None, None

    if game.turn == "white":
        game.white_time_ms = max(0, game.white_time_ms - elapsed_ms)
        if game.white_time_ms == 0:
            board = board_from_fen(game.fen)
            result, reason = outcome_from_flag(board, "white")
            return True, result, reason
    else:
        game.black_time_ms = max(0, game.black_time_ms - elapsed_ms)
        if game.black_time_ms == 0:
            board = board_from_fen(game.fen)
            result, reason = outcome_from_flag(board, "black")
            return True, result, reason

    game.last_move_at = now
    return False, None, None


def ensure_active(game: Game) -> None:
    if game.status != "active":
        raise ValueError("Game is not active")


def rating_field(tc: str) -> str:
    if tc == "blitz":
        return "rating_blitz"
    if tc == "rapid":
        return "rating_rapid"
    return "rating_classic"


def games_field(tc: str) -> str:
    if tc == "blitz":
        return "games_blitz"
    if tc == "rapid":
        return "games_rapid"
    return "games_classic"


def calc_elo(white_rating: int, black_rating: int, result: str, white_games: int, black_games: int) -> tuple[int, int]:
    # result: white|black|draw
    def expected(a: float, b: float) -> float:
        return 1 / (1 + 10 ** ((b - a) / 400))

    if result == "white":
        sw, sb = 1.0, 0.0
    elif result == "black":
        sw, sb = 0.0, 1.0
    else:
        sw, sb = 0.5, 0.5

    ew = expected(white_rating, black_rating)
    eb = expected(black_rating, white_rating)
    kw = 32 if white_games < 30 else 16
    kb = 32 if black_games < 30 else 16
    new_white = round(white_rating + kw * (sw - ew))
    new_black = round(black_rating + kb * (sb - eb))
    return new_white, new_black


async def finish_game(db: AsyncSession, game: Game, result: str, reason: str) -> None:
    game.status = "finished"
    game.result = result
    game.finish_reason = reason
    game.finished_at = utcnow()
    game.last_move_at = None

    # Update Elo only for PvP games (both real users)
    if game.mode in ("pvp_link", "pvp_match") and game.white_id and game.black_id:
        w = (await db.execute(select(User).where(User.telegram_id == game.white_id))).scalar_one()
        b = (await db.execute(select(User).where(User.telegram_id == game.black_id))).scalar_one()
        rf = rating_field(game.time_control)
        gf = games_field(game.time_control)
        wr, br = getattr(w, rf), getattr(b, rf)
        wg, bg = getattr(w, gf), getattr(b, gf)
        new_wr, new_br = calc_elo(wr, br, result, wg, bg)
        setattr(w, rf, new_wr)
        setattr(b, rf, new_br)
        setattr(w, gf, wg + 1)
        setattr(b, gf, bg + 1)
        db.add(w)
        db.add(b)
