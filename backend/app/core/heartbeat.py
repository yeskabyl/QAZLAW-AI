"""A sign of life from the worker, which has no port that a health check could call.

``python -m app.core.heartbeat`` exits with 0 while a worker is alive. It imports little on purpose:
Docker runs it every few seconds.
"""

import asyncio
import sys

from redis.asyncio import Redis

from app.core.settings import load_settings

KEY = "qazlaw:worker:heartbeat"
INTERVAL_S = 5
LIFETIME_S = 20


async def beat(redis: Redis) -> None:
    while True:
        await redis.set(KEY, "alive", ex=LIFETIME_S)
        await asyncio.sleep(INTERVAL_S)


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
