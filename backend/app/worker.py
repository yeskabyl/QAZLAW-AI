"""The process that does slow work. The API only stores tasks; a worker picks them up."""

import asyncio
import logging
import signal
from collections.abc import Collection
from contextlib import suppress

from app.core.container import open_container
from app.core.heartbeat import Pulse, beat
from app.core.logs import configure_logging
from app.core.settings import load_settings
from app.core.watchdog import end_if_frozen
from app.services.assistant import open_workflow, take_tasks
from app.services.documents import tidy_up
from app.services.laws import keep_fresh

log = logging.getLogger(__name__)

_TASKS_AT_ONCE = 2  # they mostly wait for the model; the search takes turns anyway


async def until_stopped(stop: asyncio.Event, jobs: Collection[asyncio.Task[None]]) -> None:
    """Wait for the signal. A job that fails also ends the worker, because Docker then starts a whole one."""
    signalled = asyncio.create_task(stop.wait())
    running: set[asyncio.Task[bool] | asyncio.Task[None]] = {signalled, *jobs}
    try:
        while not signalled.done():
            ended, running = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            for job in ended:
                job.result()
    finally:
        signalled.cancel()


async def main() -> None:
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        with suppress(NotImplementedError):  # Windows has no signal handlers in an event loop
            asyncio.get_running_loop().add_signal_handler(name, stop.set)

    async with open_container(load_settings()) as container, open_workflow(container) as workflow:
        pulse = Pulse.WITH_MODEL if container.settings.anthropic_api_key else Pulse.WITHOUT_MODEL
        jobs = [
            asyncio.create_task(end_if_frozen()),
            asyncio.create_task(beat(container.redis, pulse)),
            asyncio.create_task(keep_fresh(container)),
            asyncio.create_task(tidy_up(container)),
            *(asyncio.create_task(take_tasks(container, workflow)) for _ in range(_TASKS_AT_ONCE)),
        ]
        log.info("worker_started")
        try:
            await until_stopped(stop, jobs)
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            log.info("worker_stopped")


if __name__ == "__main__":
    configure_logging()
    asyncio.run(main())
