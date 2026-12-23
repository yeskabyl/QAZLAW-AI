"""A sign of life from the worker, which has no port that a health check could call.

``python -m app.core.heartbeat`` exits with 0 while a worker is alive. It imports little on purpose:
Docker runs it every few seconds.
"""

import asyncio
import logging
import sys
from enum import StrEnum
from typing import Literal

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.settings import load_settings

log = logging.getLogger(__name__)

KEY = "qazlaw:worker:heartbeat"
INTERVAL_S = 5
LIFETIME_S = 20


class Pulse(StrEnum):
    """The API has no key for the model, so it learns here whether the agents can work."""

    WITH_MODEL = "with_model"
    WITHOUT_MODEL = "without_model"


async def beat(redis: Redis, pulse: Pulse) -> None:
    """Runs for as long as the worker lives, also while Redis is away, so that it is heard afterwards."""
    is_heard = True
    while True:
        try:
            await redis.set(KEY, pulse, ex=LIFETIME_S)
            is_heard = True
        except (RedisError, OSError):
            if is_heard:
                log.warning("heartbeat_not_heard", extra={"service": "redis"})
            is_heard = False
        await asyncio.sleep(INTERVAL_S)


async def pulse(redis: Redis) -> Pulse | Literal["absent", "unknown"]:
    try:
        async with asyncio.timeout(1):
            found = await redis.get(KEY)
    except (RedisError, OSError):
        return "unknown"
    return Pulse(found) if found in set(Pulse) else "absent"


async def is_alive(redis: Redis) -> bool:
    return bool(await redis.exists(KEY))


async def _check() -> int:
    redis = Redis.from_url(load_settings().redis_url, socket_timeout=3, socket_connect_timeout=3)
    try:
        return 0 if await is_alive(redis) else 1
    finally:
        await redis.aclose()


if __name__ == "__main__":
    sys.exit(asyncio.run(_check()))
