"""Waking up other processes through Redis.

A signal says only "look again" and carries no data. Everyone who waits also looks at the database every
few seconds, so a lost signal, or a Redis that is down, costs time and nothing else.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from redis.asyncio import Redis
from redis.asyncio.client import PubSub
from redis.exceptions import RedisError

log = logging.getLogger(__name__)

WORK = "qazlaw:work"
_LOST = (RedisError, OSError)


def task_channel(task_id: str) -> str:
    return f"qazlaw:task:{task_id}"


class Listener:
    def __init__(self, pubsub: PubSub | None) -> None:
        self._pubsub = pubsub

    async def wait(self, timeout_s: float) -> None:
        """Return when a signal arrives, or after the timeout."""
        if self._pubsub is not None:
            try:
                await self._pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout_s)
                return
            except _LOST:
                log.warning("signal_lost", extra={"service": "redis"})
        await asyncio.sleep(timeout_s)


class Signals:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def send(self, channel: str) -> None:
        try:
            await self._redis.publish(channel, "")
        except _LOST:
            log.warning("signal_not_sent", extra={"service": "redis"})

    @asynccontextmanager
    async def listen(self, channel: str) -> AsyncIterator[Listener]:
        """Signals sent after this has started are not missed, even if ``wait`` is called later."""
        pubsub = self._redis.pubsub()
        try:
            try:
                await pubsub.subscribe(channel)
                await pubsub.get_message(timeout=1)  # the confirmation
            except _LOST:
                log.warning("signal_lost", extra={"service": "redis"})
                yield Listener(None)
            else:
                yield Listener(pubsub)
        finally:
            with suppress(*_LOST):
                await pubsub.aclose()  # type: ignore[no-untyped-call]
