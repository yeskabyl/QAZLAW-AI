"""What the processes do when something around them fails: Redis, one of their own jobs, or everything."""

import asyncio
import json
import subprocess
import sys
from collections import Counter
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app import worker
from app.core import heartbeat
from app.core.container import connect_redis
from app.core.signals import WORK, Signals
from app.worker import until_stopped

pytestmark = pytest.mark.asyncio


async def test_the_heartbeat_is_heard_again_when_redis_comes_back(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(heartbeat, "INTERVAL_S", 0.01)
    server = FakeServer()
    redis = FakeAsyncRedis(server=server, decode_responses=True)
    server.connected = False
    beating = asyncio.create_task(heartbeat.beat(redis, heartbeat.Pulse.WITH_MODEL))
    await asyncio.sleep(0.1)
    assert await heartbeat.pulse(redis) == "unknown"
    server.connected = True
    await asyncio.sleep(0.1)
    assert await heartbeat.pulse(redis) == "with_model"
    beating.cancel()
    assert [record.msg for record in caplog.records] == ["heartbeat_not_heard"], "one line, not one per beat"


async def test_a_redis_that_accepts_calls_but_never_answers_is_given_up() -> None:
    silent = await asyncio.start_server(lambda reader, writer: asyncio.sleep(60), "127.0.0.1", 0)
    port = silent.sockets[0].getsockname()[1]
    signals = Signals(connect_redis(f"redis://127.0.0.1:{port}/0", patience_s=0.1))
    async with asyncio.timeout(3):
        await signals.send(WORK)
        async with signals.listen(WORK) as listener:
            await listener.wait(0.01)
    silent.close()


async def test_a_failed_job_ends_the_worker_and_a_finished_one_does_not() -> None:
    async def finishes() -> None: ...

    async def fails() -> None:
        await asyncio.sleep(0.05)
        raise LookupError  # not OSError: running out of time is one too

    async def goes_on() -> None:
        await asyncio.sleep(60)

    others = [asyncio.create_task(goes_on()), asyncio.create_task(finishes())]
    with pytest.raises(LookupError):
        async with asyncio.timeout(3):
            await until_stopped(asyncio.Event(), [*others, asyncio.create_task(fails())])
    stop = asyncio.Event()
    waiting = asyncio.create_task(until_stopped(stop, others))
    await asyncio.sleep(0.05)
    assert not waiting.done()
    stop.set()
    await waiting
    others[0].cancel()


async def test_the_worker_starts_each_of_its_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the first one a worker that hangs would never be replaced, and nobody would notice."""
    jobs, started = ("end_if_frozen", "beat", "keep_fresh", "tidy_up", "take_tasks"), []

    def job(name: str) -> Callable[..., Coroutine[None, None, None]]:
        async def begin(*_: object) -> None:
            started.append(name)
            await asyncio.sleep(0.05)
            raise LookupError  # this ends the worker, when all others have begun

        return begin

    @asynccontextmanager
    async def opened(_: object) -> AsyncIterator[SimpleNamespace]:
        yield SimpleNamespace(settings=SimpleNamespace(anthropic_api_key=None), redis=None)

    for name in jobs:
        monkeypatch.setattr(worker, name, job(name))
    monkeypatch.setattr(worker, "open_container", opened)
    monkeypatch.setattr(worker, "open_workflow", opened)
    monkeypatch.setattr(worker, "load_settings", lambda: None)
    with pytest.raises(LookupError):
        async with asyncio.timeout(3):
            await worker.main()
    assert Counter(started) == Counter([*jobs, "take_tasks"])


async def test_the_last_words_of_a_crashed_process_hold_no_text() -> None:
    program = (
        "from app.core.logs import configure_logging; configure_logging(); raise ValueError('SECRET-CLAUSE')"
    )
    done = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, timeout=60)
    assert done.returncode == 1
    assert "SECRET-CLAUSE" not in done.stdout + done.stderr
    line = json.loads(done.stdout)
    assert (line["event"], line["error"], line["level"]) == ("crashed", "ValueError", "critical")
