"""The connections a process needs, opened once and passed in explicitly."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.settings import Settings
from app.database.engine import Sessions, create_engine, create_sessions


@dataclass(frozen=True)
class Container:
    settings: Settings
    engine: AsyncEngine
    sessions: Sessions
    redis: Redis


def connect_redis(url: str, patience_s: float = 2.0) -> Redis:
    """Redis is never worth waiting for: whoever uses it can do without."""
    return Redis.from_url(
        url, decode_responses=True, socket_connect_timeout=patience_s, socket_timeout=patience_s
    )


@asynccontextmanager
async def open_container(settings: Settings) -> AsyncIterator[Container]:
    engine = create_engine(settings)
    redis = connect_redis(settings.redis_url)
    try:
        yield Container(settings, engine, create_sessions(engine), redis)
    finally:
        await redis.aclose()
        await engine.dispose()
