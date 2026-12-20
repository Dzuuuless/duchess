from __future__ import annotations
from pydantic import BaseModel, Field
from typing import Optional, Literal, List
from datetime import datetime
import uuid


TimeControl = Literal["classic", "rapid", "blitz"]
Mode = Literal["pvp_link", "pvp_match", "ai"]
AiLevel = Literal["easy", "medium", "hard"]


class UserOut(BaseModel):
    telegram_id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    language: str
    rating_classic: int
    rating_rapid: int
    rating_blitz: int
    games_classic: int
    games_rapid: int
    games_blitz: int


class AuthOut(BaseModel):
    user: UserOut


class CreateGameIn(BaseModel):
    mode: Mode
    time_control: TimeControl
    ai_level: Optional[AiLevel] = None
    color: Optional[Literal["white", "black", "random"]] = "random"


class GameOut(BaseModel):
    id: uuid.UUID
    white_id: Optional[int]
    black_id: Optional[int]
    ai_level: Optional[str]
    mode: str
    time_control: str
    initial_seconds: int
    increment_seconds: int
    fen: str
    pgn: str
    status: str
    result: Optional[str]
    finish_reason: Optional[str]
    turn: str
    white_time_ms: int
    black_time_ms: int
    last_move_at: Optional[datetime]
    draw_offer_by: Optional[int]
    created_at: datetime
    finished_at: Optional[datetime]
    legal_moves: Optional[List[str]] = None
    your_color: Optional[str] = None
    last_move_uci: Optional[str] = None


class MoveIn(BaseModel):
    from_sq: str = Field(alias="from")
    to_sq: str = Field(alias="to")
    promotion: Optional[str] = None

    model_config = {"populate_by_name": True}


class MoveOut(BaseModel):
    ok: bool
    game: GameOut


class RatingRow(BaseModel):
    telegram_id: int
    username: Optional[str]
    first_name: Optional[str]
    rating: int
    games: int


class RatingOut(BaseModel):
    pool: str
    rows: List[RatingRow]
