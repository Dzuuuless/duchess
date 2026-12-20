from __future__ import annotations
import random
import chess
import chess.engine
from dataclasses import dataclass
from typing import Optional

from app.core.config import settings


@dataclass
class AiMove:
    uci: str


def _pick_random_move(board: chess.Board) -> str:
    moves = list(board.legal_moves)
    return random.choice(moves).uci()


def choose_ai_move(fen: str, level: str) -> str:
    """Return UCI move for given level.

    Levels:
      - easy: depth 1-2, 35% random move
      - medium: depth 6
      - hard: depth 12
    """
    board = chess.Board(fen)

    # Easy: sometimes random blunder
    if level == "easy" and random.random() < 0.35:
        return _pick_random_move(board)

    depth_map = {"easy": 2, "medium": 6, "hard": 12}
    depth = depth_map.get(level, 2)

    try:
        with chess.engine.SimpleEngine.popen_uci(settings.stockfish_path) as engine:
            engine.configure({"Threads": settings.stockfish_threads, "Hash": settings.stockfish_hash_mb})
            limit = chess.engine.Limit(depth=depth, time=0.5 if level == "easy" else 1.0)
            result = engine.play(board, limit)
            if result.move is None:
                return _pick_random_move(board)
            # For easy add a bit of imperfection: if many legal moves, occasionally pick 2nd best is complex;
            # keep simple with random chance already applied.
            return result.move.uci()
    except Exception:
        # Fallback: random legal move (keeps MVP playable even without stockfish binary)
        return _pick_random_move(board)
