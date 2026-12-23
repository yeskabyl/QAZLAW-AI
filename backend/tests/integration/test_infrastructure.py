"""Phase 1 against real services: migrations, health checks and the worker's heartbeat."""

import asyncio
import contextlib
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.app import create_app
from app.core import heartbeat
from app.core.container import Container
from app.core.settings import Settings
from app.database.engine import expected_revision, is_migrated
from app.database.models import Base
from tests.integration.conftest import migrate, service_settings

pytestmark = pytest.mark.asyncio(loop_scope="session")


@contextlib.asynccontextmanager
async def client_for(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client,
    ):
        yield client


@pytest_asyncio.fixture(loop_scope="session")
async def empty_database(migrated_engine: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    async with migrated_engine.begin() as connection:
        await connection.run_sync(migrate, "base")
    yield migrated_engine
    async with migrated_engine.begin() as connection:
        await connection.run_sync(migrate, "head")


def _tables(connection: Connection) -> set[str]:
    return set(inspect(connection).get_table_names())


async def test_migrations_run_down_and_up_again(empty_database: AsyncEngine) -> None:
    async with empty_database.begin() as connection:
        assert await connection.run_sync(_tables) == {"alembic_version"}
        assert not list(
            await connection.scalars(text("SELECT extname FROM pg_extension WHERE extname='vector'"))
        )
        await connection.run_sync(migrate, "head")
        assert await connection.run_sync(_tables) >= {"users", "sessions"}


async def test_migrations_create_exactly_the_tables_in_the_code(migrated_engine: AsyncEngine) -> None:
    def differences(connection: Connection) -> list[object]:
        context = MigrationContext.configure(connection, opts={"compare_server_default": True})
        return list(compare_metadata(context, Base.metadata))

    async with migrated_engine.connect() as connection:
        assert await connection.run_sync(differences) == []


async def test_readiness_names_what_is_missing(container: Container, empty_database: AsyncEngine) -> None:
    async with client_for(service_settings()) as client:
        assert (await client.get("/health/live")).status_code == 200
        behind = await client.get("/health/ready")
        assert behind.status_code == 503
        assert behind.json() == {"status": "not_ready", "database": False, "redis": True}
        async with empty_database.begin() as connection:
            await connection.run_sync(migrate, "head")
        assert (await client.get("/health/ready")).json()["status"] == "ready"
    async with client_for(service_settings(redis_url="redis://127.0.0.1:1/0")) as client:
        assert (await client.get("/health/ready")).json() == {
            "status": "not_ready",
            "database": True,
            "redis": False,
        }


async def test_the_database_has_the_revision_of_this_code(container: Container) -> None:
    assert expected_revision() is not None
    assert await is_migrated(container.engine)


async def test_the_heartbeat_ends_with_the_worker(
    container: Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heartbeat, "LIFETIME_S", 1)
    assert not await heartbeat.is_alive(container.redis)
    beating = asyncio.create_task(heartbeat.beat(container.redis, heartbeat.Pulse.WITHOUT_MODEL))
    await asyncio.sleep(0.2)
    assert await heartbeat.is_alive(container.redis)
    assert await heartbeat.pulse(container.redis) == "without_model"
    beating.cancel()
    await asyncio.sleep(1.2)
    assert not await heartbeat.is_alive(container.redis)
    assert await heartbeat.pulse(container.redis) == "absent"
