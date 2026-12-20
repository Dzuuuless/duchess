from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Literal


class Settings(BaseSettings):
    # Bot / URLs
    bot_token: str = ""
    bot_username: str = "DuuChess_bot"
    webapp_url: str = "https://example.com"
    api_base_url: str = "https://example.com"

    # DB
    database_url: str = "postgresql+asyncpg://duchess:duchess@postgres:5432/duchess"

    # Security
    secret_key: str = "change_me_random_secret"

    # Time controls
    tc_classic_initial: int = 900
    tc_classic_increment: int = 10
    tc_rapid_initial: int = 600
    tc_rapid_increment: int = 5
    tc_blitz_initial: int = 180
    tc_blitz_increment: int = 2

    # Clock policy for classic/rapid when someone leaves the Mini App
    clock_leave_policy_classic: Literal["one_left_ticks", "pause_on_any_leave", "always_tick"] = "one_left_ticks"

    # Stockfish
    stockfish_path: str = "/usr/games/stockfish"
    stockfish_threads: int = 1
    stockfish_hash_mb: int = 64

    env: str = "dev"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    def normalized_database_url(self) -> str:
        """Normalize Neon/Render URLs to SQLAlchemy asyncpg format."""
        url = self.database_url
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url[len("postgresql://"):]
        return url


settings = Settings()
# Ensure engine uses normalized URL at import time
settings.database_url = settings.normalized_database_url()
