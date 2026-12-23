"""The process that does slow work. The API only stores tasks; a worker picks them up."""

import asyncio
import logging
import signal
from contextlib import suppress

from app.core.container import open_container
from app.core.heartbeat import beat
from app.core.logs import configure_logging
from app.core.settings import load_settings

log = logging.getLogger(__name__)


async def main() -> None:
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        with suppress(NotImplementedError):  # Windows has no signal handlers in an event loop
            asyncio.get_running_loop().add_signal_handler(name, stop.set)

    async with open_container(load_settings()) as container:
        heartbeat = asyncio.create_task(beat(container.redis))
        log.info("worker_started")
        try:
            await stop.wait()
        finally:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat
            log.info("worker_stopped")


if __name__ == "__main__":
    configure_logging()
    asyncio.run(main())
