from __future__ import annotations
import random
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy import select, or_, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db, SessionLocal
from app.core.telegram_auth import get_telegram_user
from app.core.config import settings
from app.models import User, Game, Move, MatchmakingQueue
from app.api.schemas import AuthOut, UserOut, CreateGameIn, GameOut, MoveIn, MoveOut, RatingOut, RatingRow
from app.services.chess_service import START_FEN, board_from_fen, apply_uci, legal_moves_uci
from app.services.game_service import (
    utcnow, get_user_color, side_to_move_id, is_blitz, apply_elapsed_time, ensure_active, finish_game,
    rating_field, games_field,
)
from app.services.ai_service import choose_ai_move
from app.ws.manager import ws_manager

router = APIRouter()


async def get_last_move_uci(db: AsyncSession, game_id: uuid.UUID) -> str | None:
    row = (await db.execute(select(Move.uci).where(Move.game_id == game_id).order_by(desc(Move.ply)).limit(1))).scalar_one_or_none()
    return row


async def broadcast_game(game: Game, last_move_uci: str | None = None):
    await ws_manager.broadcast(str(game.id), {
        "type": "game_update",
        "game": {
            "id": str(game.id),
            "fen": game.fen,
            "pgn": game.pgn,
            "turn": game.turn,
            "status": game.status,
            "result": game.result,
            "finish_reason": game.finish_reason,
            "white_time_ms": game.white_time_ms,
            "black_time_ms": game.black_time_ms,
            "last_move_at": game.last_move_at.isoformat() if game.last_move_at else None,
            "draw_offer_by": game.draw_offer_by,
            "white_id": game.white_id,
            "black_id": game.black_id,
            "mode": game.mode,
            "last_move_uci": last_move_uci,
        }
    })


def tc_params(tc: str) -> tuple[int, int]:
    if tc == "classic":
        return settings.tc_classic_initial, settings.tc_classic_increment
    if tc == "rapid":
        return settings.tc_rapid_initial, settings.tc_rapid_increment
    return settings.tc_blitz_initial, settings.tc_blitz_increment


def is_ai_game(game: Game) -> bool:
    return game.mode == "ai"


def game_to_out(game: Game, viewer_id: Optional[int] = None, last_move_uci: Optional[str] = None) -> GameOut:
    board = board_from_fen(game.fen)
    legal = legal_moves_uci(board) if game.status == "active" else []
    return GameOut(
        id=game.id,
        white_id=game.white_id,
        black_id=game.black_id,
        ai_level=game.ai_level,
        mode=game.mode,
        time_control=game.time_control,
        initial_seconds=game.initial_seconds,
        increment_seconds=game.increment_seconds,
        fen=game.fen,
        pgn=game.pgn,
        status=game.status,
        result=game.result,
        finish_reason=game.finish_reason,
        turn=game.turn,
        white_time_ms=game.white_time_ms,
        black_time_ms=game.black_time_ms,
        last_move_at=game.last_move_at,
        draw_offer_by=game.draw_offer_by,
        created_at=game.created_at,
        finished_at=game.finished_at,
        legal_moves=legal,
        your_color=get_user_color(game, viewer_id) if viewer_id else None,
        last_move_uci=last_move_uci,
    )


async def get_or_create_user(db: AsyncSession, tg: dict) -> User:
    res = await db.execute(select(User).where(User.telegram_id == tg["id"]))
    user = res.scalar_one_or_none()
    if user:
        # Update profile fields
        user.username = tg.get("username")
        user.first_name = tg.get("first_name")
        # keep language if set
        return user
    user = User(
        telegram_id=tg["id"],
        username=tg.get("username"),
        first_name=tg.get("first_name"),
        language=tg.get("language_code", "ru")[:2] if tg.get("language_code") in ("ru", "en") else "ru",
    )
    db.add(user)
    await db.flush()
    return user


@router.post("/auth", response_model=AuthOut)
async def auth(tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    user = await get_or_create_user(db, tg)
    await db.commit()
    await db.refresh(user)
    return AuthOut(user=UserOut(
        telegram_id=user.telegram_id,
        username=user.username,
        first_name=user.first_name,
        language=user.language,
        rating_classic=user.rating_classic,
        rating_rapid=user.rating_rapid,
        rating_blitz=user.rating_blitz,
        games_classic=user.games_classic,
        games_rapid=user.games_rapid,
        games_blitz=user.games_blitz,
    ))


@router.get("/games/active", response_model=list[GameOut])
async def active_games(tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    uid = tg["id"]
    res = await db.execute(
        select(Game).where(
            or_(Game.white_id == uid, Game.black_id == uid),
            Game.status.in_(["waiting", "active"])
        ).order_by(desc(Game.created_at))
    )
    games = res.scalars().all()
    # apply clock for timed games that might have flagged while away (AI games are untimed)
    changed = False
    for g in games:
        if g.status == "active" and not is_ai_game(g):
            flagged, result, reason = await apply_elapsed_time(g)
            if flagged and result and reason:
                await finish_game(db, g, result, reason)
                changed = True
    if changed:
        await db.commit()
        # refresh list
        res = await db.execute(
            select(Game).where(
                or_(Game.white_id == uid, Game.black_id == uid),
                Game.status.in_(["waiting", "active", "finished"])  # include just-finished? keep active/waiting
            ).order_by(desc(Game.created_at))
        )
        games = [g for g in res.scalars().all() if g.status in ("waiting", "active")]
    return [game_to_out(g, uid) for g in games]


@router.post("/games", response_model=GameOut)
async def create_game(payload: CreateGameIn, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    user = await get_or_create_user(db, tg)
    initial, inc = tc_params(payload.time_control)
    initial_ms = initial * 1000

    # Determine colors
    color = payload.color or "random"
    if color == "random":
        color = random.choice(["white", "black"])

    white_id = None
    black_id = None
    ai_level = None
    mode = payload.mode
    status = "waiting"

    if mode == "ai":
        if not payload.ai_level:
            raise HTTPException(status_code=400, detail="ai_level required for AI mode")
        ai_level = payload.ai_level
        if color == "white":
            white_id, black_id = user.telegram_id, None
        else:
            white_id, black_id = None, user.telegram_id
        status = "active"  # starts immediately
    elif mode == "pvp_link":
        # creator takes chosen color; opponent fills the other on join
        if color == "white":
            white_id = user.telegram_id
        else:
            black_id = user.telegram_id
        status = "waiting"
    elif mode == "pvp_match":
        # enqueue and try to match immediately
        # Simplified: handled by /matchmaking/join endpoint; here just create waiting? Better use separate endpoint.
        raise HTTPException(status_code=400, detail="Use /api/matchmaking/join for matchmaking")
    else:
        raise HTTPException(status_code=400, detail="Unknown mode")

    game = Game(
        id=uuid.uuid4(),
        white_id=white_id,
        black_id=black_id,
        ai_level=ai_level,
        mode=mode,
        time_control=payload.time_control,
        initial_seconds=initial,
        increment_seconds=inc,
        fen=START_FEN,
        pgn="",
        status=status,
        turn="white",
        white_time_ms=initial_ms,
        black_time_ms=initial_ms,
        last_move_at=(None if (status == "active" and mode == "ai") else (utcnow() if status == "active" else None)),
    )
    db.add(game)
    await db.flush()

    # If AI game and AI is white, make AI move immediately
    if mode == "ai" and game.white_id is None and game.status == "active":
        await _make_ai_move_if_needed(db, game)

    await db.commit()
    await db.refresh(game)
    return game_to_out(game, user.telegram_id)


@router.post("/games/{game_id}/join", response_model=GameOut)
async def join_game(game_id: uuid.UUID, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    user = await get_or_create_user(db, tg)
    res = await db.execute(select(Game).where(Game.id == game_id))
    game = res.scalar_one_or_none()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    if game.status != "waiting":
        # allow re-open
        if get_user_color(game, user.telegram_id):
            return game_to_out(game, user.telegram_id)
        raise HTTPException(status_code=400, detail="Game is not joinable")

    uid = user.telegram_id
    if game.white_id == uid or game.black_id == uid:
        last_uci = await get_last_move_uci(db, game.id)
    return game_to_out(game, uid, last_uci)
    if game.white_id and game.black_id:
        raise HTTPException(status_code=400, detail="Game already has two players")

    if game.white_id is None:
        game.white_id = uid
    else:
        game.black_id = uid

    # Start game when both present
    if game.white_id and game.black_id:
        game.status = "active"
        game.last_move_at = utcnow()

    await db.commit()
    await db.refresh(game)
    await broadcast_game(game)
    return game_to_out(game, uid)


@router.get("/games/{game_id}", response_model=GameOut)
async def get_game(game_id: uuid.UUID, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    uid = tg["id"]
    res = await db.execute(select(Game).where(Game.id == game_id))
    game = res.scalar_one_or_none()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    # Tick clock for flag detection on read (important for blitz). AI games are untimed.
    if game.status == "active" and not is_ai_game(game):
        flagged, result, reason = await apply_elapsed_time(game)
        if flagged and result and reason:
            await finish_game(db, game, result, reason)
            await db.commit()
            await db.refresh(game)
    return game_to_out(game, uid)


async def _apply_move(db: AsyncSession, game: Game, uci: str) -> Move:
    board = board_from_fen(game.fen)
    mr = apply_uci(board, uci)
    # increment for the side that just moved
    if game.turn == "white":
        game.white_time_ms += game.increment_seconds * 1000
    else:
        game.black_time_ms += game.increment_seconds * 1000

    # determine ply
    res = await db.execute(select(Move).where(Move.game_id == game.id))
    existing = res.scalars().all()
    move_row = Move(
        game_id=game.id,
        ply=len(existing) + 1,
        uci=mr.uci,
        san=mr.san,
        fen_after=mr.fen_after,
    )

    game.fen = mr.fen_after
    # Simple PGN-ish SAN list
    san_list = [m.san for m in existing] + [mr.san]
    game.pgn = _sans_to_pgn(san_list)
    game.turn = mr.turn
    game.last_move_at = None if is_ai_game(game) else utcnow()
    game.draw_offer_by = None  # any move cancels draw offer

    db.add(move_row)

    if mr.is_game_over:
        await finish_game(db, game, mr.result or "draw", mr.reason or "draw")
    return move_row


def _sans_to_pgn(sans: list[str]) -> str:
    parts = []
    for i in range(0, len(sans), 2):
        move_no = i // 2 + 1
        white = sans[i]
        black = sans[i + 1] if i + 1 < len(sans) else ""
        if black:
            parts.append(f"{move_no}. {white} {black}")
        else:
            parts.append(f"{move_no}. {white}")
    return " ".join(parts)


async def _make_ai_move_if_needed(db: AsyncSession, game: Game) -> None:
    if game.status != "active" or game.mode != "ai" or not game.ai_level:
        return
    # AI plays the side that has no user id
    ai_color = None
    if game.white_id is None:
        ai_color = "white"
    elif game.black_id is None:
        ai_color = "black"
    if ai_color != game.turn:
        return

    # AI games are untimed (no flag).

    uci = choose_ai_move(game.fen, game.ai_level)
    try:
        await _apply_move(db, game, uci)
    except Exception:
        # fallback random legal
        board = board_from_fen(game.fen)
        legal = legal_moves_uci(board)
        if not legal:
            return
        await _apply_move(db, game, random.choice(legal))


async def _make_ai_move_background(game_id: uuid.UUID):
    async with SessionLocal() as db:
        res = await db.execute(select(Game).where(Game.id == game_id))
        game = res.scalar_one_or_none()
        if not game or game.status != "active" or not is_ai_game(game):
            return
        await _make_ai_move_if_needed(db, game)
        await db.commit()
        await db.refresh(game)
        last_uci = await get_last_move_uci(db, game.id)
        await broadcast_game(game, last_uci)


@router.post("/games/{game_id}/move", response_model=MoveOut)
async def make_move(game_id: uuid.UUID, payload: MoveIn, background_tasks: BackgroundTasks, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    uid = tg["id"]
    res = await db.execute(select(Game).where(Game.id == game_id))
    game = res.scalar_one_or_none()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    ensure_active(game)

    color = get_user_color(game, uid)
    if not color:
        raise HTTPException(status_code=403, detail="Not your game")
    if color != game.turn:
        raise HTTPException(status_code=400, detail="Not your turn")

    # apply elapsed time and check flag (AI games are untimed)
    if not is_ai_game(game):
        flagged, result, reason = await apply_elapsed_time(game)
        if flagged and result and reason:
            await finish_game(db, game, result, reason)
            await db.commit()
            await db.refresh(game)
            return MoveOut(ok=False, game=game_to_out(game, uid))

    # Build UCI
    uci = f"{payload.from_sq}{payload.to_sq}{(payload.promotion or '').lower()}"
    try:
        await _apply_move(db, game, uci)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    await db.commit()
    await db.refresh(game)
    last_uci = await get_last_move_uci(db, game.id)
    await broadcast_game(game, last_uci)

    # AI reply in background for snappier UX (client will get WS update)
    if game.status == "active" and is_ai_game(game):
        background_tasks.add_task(_make_ai_move_background, game.id)

    return MoveOut(ok=True, game=game_to_out(game, uid, last_uci))


@router.post("/games/{game_id}/resign", response_model=GameOut)
async def resign(game_id: uuid.UUID, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    uid = tg["id"]
    res = await db.execute(select(Game).where(Game.id == game_id))
    game = res.scalar_one_or_none()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    if game.status not in ("active", "waiting"):
        return game_to_out(game, uid)
    color = get_user_color(game, uid)
    if not color:
        raise HTTPException(status_code=403, detail="Not your game")

    if game.status == "waiting":
        game.status = "aborted"
        game.finish_reason = "aborted"
        game.finished_at = utcnow()
    else:
        result = "black" if color == "white" else "white"
        await finish_game(db, game, result, "resign")
    await db.commit()
    await db.refresh(game)
    await broadcast_game(game)
    return game_to_out(game, uid)


@router.post("/games/{game_id}/draw", response_model=GameOut)
async def draw_action(game_id: uuid.UUID, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    uid = tg["id"]
    res = await db.execute(select(Game).where(Game.id == game_id))
    game = res.scalar_one_or_none()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    ensure_active(game)
    color = get_user_color(game, uid)
    if not color:
        raise HTTPException(status_code=403, detail="Not your game")
    if game.mode == "ai":
        # In AI mode, accept as draw immediately (friendly)
        await finish_game(db, game, "draw", "draw_agreed")
        await db.commit()
        await db.refresh(game)
        await broadcast_game(game)
        return game_to_out(game, uid)

    if game.draw_offer_by is None:
        game.draw_offer_by = uid
    elif game.draw_offer_by == uid:
        # toggle off
        game.draw_offer_by = None
    else:
        # opponent accepts
        await finish_game(db, game, "draw", "draw_agreed")
    await db.commit()
    await db.refresh(game)
    await broadcast_game(game)
    return game_to_out(game, uid)


@router.post("/games/{game_id}/postpone", response_model=GameOut)
async def postpone(game_id: uuid.UUID, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    uid = tg["id"]
    res = await db.execute(select(Game).where(Game.id == game_id))
    game = res.scalar_one_or_none()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    color = get_user_color(game, uid)
    if not color:
        raise HTTPException(status_code=403, detail="Not your game")
    if is_blitz(game):
        raise HTTPException(status_code=400, detail="Blitz games cannot be postponed")
    # For classic/rapid we just keep game active; clocks are handled by policy on presence.
    # Mark leaving timestamp.
    now = utcnow()
    if color == "white":
        game.white_left_at = now
    else:
        game.black_left_at = now
    await db.commit()
    await db.refresh(game)
    await broadcast_game(game)
    return game_to_out(game, uid)


@router.post("/games/{game_id}/heartbeat", response_model=GameOut)
async def heartbeat(game_id: uuid.UUID, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    """Called by Mini App periodically to indicate presence; also applies clock/flag."""
    uid = tg["id"]
    res = await db.execute(select(Game).where(Game.id == game_id))
    game = res.scalar_one_or_none()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    color = get_user_color(game, uid)
    if color == "white":
        game.white_left_at = None
    elif color == "black":
        game.black_left_at = None

    if game.status == "active" and not is_ai_game(game):
        # Apply clock according to policy
        flagged, result, reason = await _tick_by_policy(game)
        if flagged and result and reason:
            await finish_game(db, game, result, reason)

    await db.commit()
    await db.refresh(game)
    return game_to_out(game, uid)


async def _tick_by_policy(game: Game) -> tuple[bool, Optional[str], Optional[str]]:
    """Apply elapsed time depending on leave policy and presence."""
    if not game.last_move_at:
        return False, None, None
    policy = settings.clock_leave_policy_classic
    # blitz always ticks
    if game.time_control == "blitz" or policy == "always_tick":
        return await apply_elapsed_time(game)

    white_here = game.white_left_at is None
    black_here = game.black_left_at is None

    if policy == "pause_on_any_leave":
        if not (white_here and black_here):
            # pause: just move last_move_at forward so no time elapses
            game.last_move_at = utcnow()
            return False, None, None
        return await apply_elapsed_time(game)

    # one_left_ticks (default): if both away pause, if one away tick (so leaver's clock runs)
    if not white_here and not black_here:
        game.last_move_at = utcnow()
        return False, None, None
    # if only one away, normal ticking applies (the side to move loses time) — this matches "тикнут при выходе одного"
    return await apply_elapsed_time(game)


@router.get("/rating", response_model=RatingOut)
async def rating(pool: str = "classic", db: AsyncSession = Depends(get_db)):
    if pool not in ("classic", "rapid", "blitz"):
        raise HTTPException(status_code=400, detail="Invalid pool")
    rf = rating_field(pool)
    gf = games_field(pool)
    # simple query
    res = await db.execute(select(User).order_by(desc(getattr(User, rf))).limit(100))
    users = res.scalars().all()
    rows = [RatingRow(
        telegram_id=u.telegram_id,
        username=u.username,
        first_name=u.first_name,
        rating=getattr(u, rf),
        games=getattr(u, gf),
    ) for u in users]
    return RatingOut(pool=pool, rows=rows)


@router.get("/stats/me", response_model=UserOut)
async def stats_me(tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    user = await get_or_create_user(db, tg)
    await db.commit()
    return UserOut(
        telegram_id=user.telegram_id,
        username=user.username,
        first_name=user.first_name,
        language=user.language,
        rating_classic=user.rating_classic,
        rating_rapid=user.rating_rapid,
        rating_blitz=user.rating_blitz,
        games_classic=user.games_classic,
        games_rapid=user.games_rapid,
        games_blitz=user.games_blitz,
    )


@router.post("/settings/language", response_model=UserOut)
async def set_language(lang: str, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    if lang not in ("ru", "en"):
        raise HTTPException(status_code=400, detail="Unsupported language")
    user = await get_or_create_user(db, tg)
    user.language = lang
    await db.commit()
    await db.refresh(user)
    return UserOut(
        telegram_id=user.telegram_id, username=user.username, first_name=user.first_name, language=user.language,
        rating_classic=user.rating_classic, rating_rapid=user.rating_rapid, rating_blitz=user.rating_blitz,
        games_classic=user.games_classic, games_rapid=user.games_rapid, games_blitz=user.games_blitz,
    )


# --- Matchmaking ---

@router.post("/matchmaking/join", response_model=GameOut)
async def matchmaking_join(payload: CreateGameIn, tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    if payload.time_control not in ("classic", "rapid", "blitz"):
        raise HTTPException(status_code=400, detail="Invalid time control")
    user = await get_or_create_user(db, tg)
    uid = user.telegram_id
    pool = payload.time_control

    # If user already has a waiting matchmaking game for this pool, return it
    existing_game_res = await db.execute(
        select(Game).where(
            Game.mode == "pvp_match",
            Game.status == "waiting",
            Game.time_control == pool,
            or_(Game.white_id == uid, Game.black_id == uid),
        ).order_by(desc(Game.created_at))
    )
    existing_game = existing_game_res.scalars().first()
    if existing_game:
        return game_to_out(existing_game, uid)

    # Try to find another waiting matchmaking game (acts as queue) - FIFO
    qres = await db.execute(
        select(Game).where(
            Game.mode == "pvp_match",
            Game.status == "waiting",
            Game.time_control == pool,
        ).order_by(Game.created_at)
    )
    candidates = [g for g in qres.scalars().all() if g.white_id != uid and g.black_id is None]
    opponent_game = candidates[0] if candidates else None

    if opponent_game:
        opponent_game.black_id = uid
        # Randomize colors 50/50
        if random.random() < 0.5:
            opponent_game.white_id, opponent_game.black_id = opponent_game.black_id, opponent_game.white_id
        opponent_game.status = "active"
        opponent_game.last_move_at = utcnow()
        await db.commit()
        await db.refresh(opponent_game)
        await broadcast_game(opponent_game)
        # Best-effort Telegram notifications
        try:
            from app.services.notify_service import send_telegram_message
            for pid in [opponent_game.white_id, opponent_game.black_id]:
                if pid:
                    await send_telegram_message(pid, f"⚔️ Соперник найден! Откройте DuChess и продолжите партию {opponent_game.id}.")
        except Exception:
            pass
        return game_to_out(opponent_game, uid)

    # No opponent: create waiting game shell (queue)
    initial, inc = tc_params(pool)
    initial_ms = initial * 1000
    game = Game(
        id=uuid.uuid4(),
        white_id=uid,
        black_id=None,
        mode="pvp_match",
        time_control=pool,
        initial_seconds=initial,
        increment_seconds=inc,
        fen=START_FEN,
        pgn="",
        status="waiting",
        turn="white",
        white_time_ms=initial_ms,
        black_time_ms=initial_ms,
        last_move_at=None,
    )
    db.add(game)
    await db.commit()
    await db.refresh(game)
    return game_to_out(game, uid)


@router.post("/matchmaking/cancel")
async def matchmaking_cancel(tg: dict = Depends(get_telegram_user), db: AsyncSession = Depends(get_db)):
    uid = tg["id"]
    qres = await db.execute(select(MatchmakingQueue).where(MatchmakingQueue.telegram_id == uid))
    for row in qres.scalars().all():
        await db.delete(row)
    # abort waiting matchmaking games
    gres = await db.execute(select(Game).where(
        Game.mode == "pvp_match", Game.status == "waiting",
        or_(Game.white_id == uid, Game.black_id == uid)
    ))
    for g in gres.scalars().all():
        g.status = "aborted"
        g.finished_at = utcnow()
    await db.commit()
    return {"ok": True}




