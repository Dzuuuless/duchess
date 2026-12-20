from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from app.core.config import settings


def _build_engine():
    url = settings.database_url
    connect_args = {}
    # asyncpg expects ssl as bool/SSLContext, not sslmode/string modes.
    # Neon requires SSL; we detect it from normalized settings.
    if getattr(settings, "db_ssl_required", False):
        connect_args["ssl"] = True
    return create_async_engine(url, echo=False, pool_pre_ping=True, connect_args=connect_args)


engine = _build_engine()
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


class Base(DeclarativeBase):
    pass


async def get_db():
    async with SessionLocal() as session:
        yield session
