import uuid
from datetime import datetime
from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False, index=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    language: Mapped[str] = mapped_column(String(8), default="ru", nullable=False)

    rating_classic: Mapped[int] = mapped_column(Integer, default=1200, nullable=False)
    rating_rapid: Mapped[int] = mapped_column(Integer, default=1200, nullable=False)
    rating_blitz: Mapped[int] = mapped_column(Integer, default=1200, nullable=False)
    games_classic: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    games_rapid: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    games_blitz: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Game(Base):
    __tablename__ = "games"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    white_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.telegram_id"), nullable=True, index=True)
    black_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.telegram_id"), nullable=True, index=True)
    ai_level: Mapped[str | None] = mapped_column(String(16), nullable=True)  # easy|medium|hard
    mode: Mapped[str] = mapped_column(String(16), nullable=False)  # pvp_link|pvp_match|ai
    time_control: Mapped[str] = mapped_column(String(16), nullable=False)  # classic|rapid|blitz
    initial_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    increment_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    fen: Mapped[str] = mapped_column(Text, nullable=False)
    pgn: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="waiting", index=True)  # waiting|active|finished|aborted
    result: Mapped[str | None] = mapped_column(String(16), nullable=True)  # white|black|draw
    finish_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    turn: Mapped[str] = mapped_column(String(8), nullable=False, default="white")  # white|black

    white_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    black_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_move_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    draw_offer_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # telegram_id who offered draw
    white_left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    black_left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    moves: Mapped[list["Move"]] = relationship(back_populates="game", cascade="all, delete-orphan", order_by="Move.ply")


class Move(Base):
    __tablename__ = "moves"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    game_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), index=True, nullable=False)
    ply: Mapped[int] = mapped_column(Integer, nullable=False)
    uci: Mapped[str] = mapped_column(String(16), nullable=False)
    san: Mapped[str] = mapped_column(String(16), nullable=False)
    fen_after: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    game: Mapped["Game"] = relationship(back_populates="moves")


class MatchmakingQueue(Base):
    __tablename__ = "matchmaking_queue"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    time_control: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    enqueued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
