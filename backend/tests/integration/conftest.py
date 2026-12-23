"""PostgreSQL and Redis for the integration tests, from ``docker-compose.test.yml``.

PostgreSQL is always real. Without it these tests are skipped, and the summary says so. If only Redis is
missing, fakeredis stands in for it inside the test process. In CI a missing service is a failure.
"""

import base64
import io
import logging
import os
import socket
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import redirect_stdout

import pytest
import pytest_asyncio
from alembic import command
from fakeredis import FakeAsyncRedis, FakeServer
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core import container as container_module
from app.core.container import Container, connect_redis, open_container
from app.core.logs import configure_logging
from app.core.settings import Settings
from app.database.engine import alembic_config, create_engine
from app.database.models import Base

REDIS = ("127.0.0.1", 56379)


def _redis_is_running() -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(REDIS) == 0


@pytest.fixture(scope="session", autouse=True)
def redis_or_stand_in() -> Iterator[None]:
    if _redis_is_running():
        yield
        return
    if os.environ.get("CI"):
        pytest.fail("start docker-compose.test.yml first (no Redis)")
    server = FakeServer(server_type="redis")

    def connect(url: str) -> Redis:
        if f":{REDIS[1]}/" not in url:
            return connect_redis(url)
        return FakeAsyncRedis(server=server, decode_responses=True)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(container_module, "connect_redis", connect)
        yield


@pytest.fixture
def all_logs(capsys: pytest.CaptureFixture[str]) -> Iterator[Callable[[], str]]:
    """Everything that a real process would print, down to the smallest detail. Call it once, at the end."""
    names = [None, *logging.root.manager.loggerDict]
    before = {name: (logging.getLogger(name).handlers, logging.getLogger(name).disabled) for name in names}
    level = logging.getLogger().level
    lines = io.StringIO()  # pytest closes its own stream between the preparation and the test
    with redirect_stdout(lines):
        configure_logging(logging.DEBUG)
    yield lambda: "".join((lines.getvalue(), *capsys.readouterr()))
    logging.getLogger().setLevel(level)
    for name, (handlers, disabled) in before.items():
        logging.getLogger(name).handlers = handlers
        logging.getLogger(name).disabled = disabled


def service_settings(**changes: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test",
        "database_host": "127.0.0.1",
        "database_port": 55432,
        "database_name": os.environ.get("QAZLAW_TEST_DATABASE", "qazlaw_test"),
        "database_user": "test",
        "database_password": SecretStr("test"),
        "redis_url": f"redis://{REDIS[0]}:{REDIS[1]}/0",
        "encryption_key": SecretStr(base64.urlsafe_b64encode(b"k" * 32).decode()),
        "cookie_secure": False,
    }
    return Settings(_env_file=None, **(values | changes))  # type: ignore[arg-type]


def migrate(connection: Connection, target: str) -> None:
    config = alembic_config()
    config.attributes["connection"] = connection
    if target == "base":
        command.downgrade(config, target)
    else:
        command.upgrade(config, target)


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def migrated_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_engine(service_settings())
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP SCHEMA public CASCADE"))
            await connection.execute(text("CREATE SCHEMA public"))
            await connection.run_sync(migrate, "head")
    except OSError as error:
        message = f"start docker-compose.test.yml first ({type(error).__name__})"
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(loop_scope="session")
async def container(migrated_engine: AsyncEngine) -> AsyncIterator[Container]:
    """Open connections to an empty database and an empty Redis."""
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with migrated_engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE {tables} CASCADE"))
    async with open_container(service_settings()) as opened:
        await opened.redis.flushdb()
        yield opened
