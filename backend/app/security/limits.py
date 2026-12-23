"""How often somebody may do something.

Redis counts for all processes together. While it is down each process counts for itself, so there is still
a limit, only a looser one.
"""

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

log = logging.getLogger(__name__)

_PATIENCE_S = 1.0
_PAUSE_S = 10.0  # after a failure, count here for a while instead of waiting for Redis every time
_MOST_REMEMBERED = 10_000


@dataclass(frozen=True)
class Limit:
    name: str
    most: int
    window_s: int


SIGN_IN = Limit("sign-in", 10, 15 * 60)  # attempts for one account
SIGN_IN_ALL = Limit("sign-in-all", 120, 60)  # by everybody: checking a password is slow on purpose
REQUESTS = Limit("requests", 600, 60)  # by one user
TASKS = Limit("tasks", 30, 60 * 60)
UPLOADS = Limit("uploads", 30, 60 * 60)
MOST_LIVE = 20  # connections of one user that wait for news of a task; each process counts its own


class Limiter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._own: dict[str, tuple[int, float]] = {}  # key -> count, end of the window
        self._alone_until = 0.0

    async def hit(self, limit: Limit, who: str) -> int | None:
        """Count one more attempt. If it is one too many, return how many seconds are left to wait."""
        key = _key(limit, who)
        count, left = await self._counted(key, limit.window_s)
        return max(left, 1) if count > limit.most else None

    async def forget(self, limit: Limit, who: str) -> None:
        key = _key(limit, who)
        self._own.pop(key, None)
        try:
            async with asyncio.timeout(_PATIENCE_S):
                await self._redis.delete(key)
        except (RedisError, OSError):
            log.warning("limits_not_shared", extra={"service": "redis"})

    async def _counted(self, key: str, window_s: int) -> tuple[int, int]:
        if time.monotonic() >= self._alone_until:
            try:
                async with asyncio.timeout(_PATIENCE_S), self._redis.pipeline(transaction=True) as together:
                    # In one transaction, so that no counter can stay behind without an end.
                    together.set(key, 0, ex=window_s, nx=True)
                    together.incr(key)
                    together.ttl(key)
                    _, count, left = await together.execute()
                return int(count), int(left)
            except (RedisError, OSError):
                log.warning("limits_not_shared", extra={"service": "redis"})
                self._alone_until = time.monotonic() + _PAUSE_S
        return self._counted_here(key, window_s)

    def _counted_here(self, key: str, window_s: int) -> tuple[int, int]:
        now = time.monotonic()
        if len(self._own) >= _MOST_REMEMBERED:
            self._own = {name: item for name, item in self._own.items() if item[1] > now}
        count, end = self._own.get(key, (0, 0.0))
        if now >= end:
            count, end = 0, now + window_s
        self._own[key] = (count + 1, end)
        return count + 1, int(end - now)


def _key(limit: Limit, who: str) -> str:
    """Without the address of a person: Redis keeps no personal data."""
    return f"qazlaw:limit:{limit.name}:{hashlib.sha256(who.encode()).hexdigest()[:32]}"
