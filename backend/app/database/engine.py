"""Connections to PostgreSQL, and the check that its tables match this version of the code."""

from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.settings import Settings

type Sessions = async_sessionmaker[AsyncSession]

_BACKEND = Path(__file__).resolve().parents[2]


def create_engine(settings: Settings) -> AsyncEngine:
    # hide_parameters keeps values (contract text, for example) out of errors and logs.
    return create_async_engine(settings.database_url, hide_parameters=True, pool_pre_ping=True, pool_size=5)


def create_sessions(engine: AsyncEngine) -> Sessions:
    return async_sessionmaker(engine, expire_on_commit=False)


def alembic_config() -> Config:
    config = Config(_BACKEND / "alembic.ini")
    config.set_main_option("script_location", (_BACKEND / "migrations").as_posix())
    return config


@lru_cache
def expected_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


async def is_migrated(engine: AsyncEngine) -> bool:
    async with engine.connect() as connection:
        found = await connection.scalar(text("SELECT version_num FROM alembic_version"))
    return bool(found == expected_revision())
