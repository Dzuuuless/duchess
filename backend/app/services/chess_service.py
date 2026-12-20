from __future__ import annotations
import chess
from dataclasses import dataclass
from typing import Optional


START_FEN = chess.STARTING_FEN


@dataclass
class MoveResult:
    uci: str
    san: str
    fen_after: str
    is_game_over: bool
    result: Optional[str]  # 'white'|'black'|'draw'|None
    reason: Optional[str]  # mate|stalemate|repetition|fifty|insufficient|flag|resign|draw_agreed
    turn: str  # 'white'|'black'


def new_board() -> chess.Board:
    return chess.Board()


def board_from_fen(fen: str) -> chess.Board:
    return chess.Board(fen)


def legal_moves_uci(board: chess.Board) -> list[str]:
    return [m.uci() for m in board.legal_moves]


def apply_uci(board: chess.Board, uci: str) -> MoveResult:
    try:
        move = chess.Move.from_uci(uci)
    except ValueError as e:
        raise ValueError("Invalid UCI") from e

    if move not in board.legal_moves:
        # allow promotion inference? client should send e7e8q; keep strict
        raise ValueError("Illegal move")

    san = board.san(move)
    board.push(move)
    fen_after = board.fen()

    result = None
    reason = None
    is_over = board.is_game_over(claim_draw=True)
    if is_over:
        outcome = board.outcome(claim_draw=True)
        if outcome is None:
            result, reason = "draw", "draw"
        elif outcome.winner is True:
            result, reason = "white", "mate"
        elif outcome.winner is False:
            result, reason = "black", "mate"
        else:
            # draw
            if board.is_stalemate():
                reason = "stalemate"
            elif board.can_claim_threefold_repetition():
                reason = "repetition"
            elif board.can_claim_fifty_moves():
                reason = "fifty"
            elif board.is_insufficient_material():
                reason = "insufficient"
            else:
                reason = "draw"
            result = "draw"

    turn = "white" if board.turn == chess.WHITE else "black"
    return MoveResult(
        uci=move.uci(),
        san=san,
        fen_after=fen_after,
        is_game_over=is_over,
        result=result,
        reason=reason,
        turn=turn,
    )


def outcome_from_flag(board: chess.Board, flagged_side: str) -> tuple[str, str]:
    """When a side flags, the other side wins unless insufficient material to mate."""
    # flagged_side: 'white' or 'black'
    winner = "black" if flagged_side == "white" else "white"
    # If winner has insufficient mating material, it's a draw by insufficient material vs timeout in some rulesets,
    # but common online rule: timeout is loss unless opponent cannot possibly mate.
    # python-chess has insufficient material helpers relative to side; approximate:
    # if opponent (winner) has insufficient material, declare draw.
    # Simplified: use board's insufficient material for the winner side pieces.
    if winner == "white":
        # white wins on time only if white can mate; insufficient material => draw
        if _insufficient_for_side(board, chess.WHITE):
            return "draw", "insufficient"
    else:
        if _insufficient_for_side(board, chess.BLACK):
            return "draw", "insufficient"
    return winner, "flag"


def _insufficient_for_side(board: chess.Board, color: bool) -> bool:
    # Insufficient mating material for a given side (very conservative)
    pieces = board.pieces
    # Any pawn/rook/queen means sufficient
    if pieces(chess.PAWN, color) or pieces(chess.ROOK, color) or pieces(chess.QUEEN, color):
        return False
    knights = len(pieces(chess.KNIGHT, color))
    bishops = len(pieces(chess.BISHOP, color))
    # king only, king+minor single
    if knights + bishops <= 1:
        return True
    # two knights only is generally insufficient against lone king, but can be tricky; treat as insufficient
    if knights == 2 and bishops == 0:
        return True
    return False
