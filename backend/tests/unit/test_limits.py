"""How often somebody may do something, with Redis and without it."""

import asyncio

import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app.security.limits import Limit, Limiter

TWICE = Limit("test", most=2, window_s=1)


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


def limiter(server: FakeServer) -> Limiter:
    return Limiter(FakeAsyncRedis(server=server, decode_responses=True))


@pytest.mark.parametrize("connected", [True, False], ids=["shared", "redis-is-away"])
async def test_one_attempt_too_many_has_to_wait_for_the_end_of_the_window(
    server: FakeServer, connected: bool
) -> None:
    server.connected = connected
    limit = limiter(server)
    assert [await limit.hit(TWICE, "a") for _ in range(3)] == [None, None, 1]
    assert await limit.hit(TWICE, "b") is None
    await asyncio.sleep(1.1)
    assert await limit.hit(TWICE, "a") is None


@pytest.mark.parametrize("connected", [True, False], ids=["shared", "redis-is-away"])
async def test_a_success_clears_the_count(server: FakeServer, connected: bool) -> None:
    server.connected = connected
    limit = limiter(server)
    for _ in range(3):
        assert await limit.hit(TWICE, "a") is None
        await limit.forget(TWICE, "a")


async def test_two_processes_count_together_and_store_no_address(server: FakeServer) -> None:
    one, other = limiter(server), limiter(server)
    who = "somebody@example.org"
    assert [await item.hit(TWICE, who) for item in (one, other, one)] == [None, None, 1]
    keys = await FakeAsyncRedis(server=server, decode_responses=True).keys("*")
    assert len(keys) == 1
    assert "somebody" not in keys[0]
