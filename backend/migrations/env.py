"""Alembic entry point: ``alembic upgrade head``. The connection comes from the application settings."""

import asyncio

from alembic import context
from sqlalchemy import Connection

from app.core.settings import load_settings
from app.database.engine import create_engine
from app.database.models import Base


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_server_default=True)
    with context.begin_transaction():
        context.run_migrations()


async def _connect_and_run() -> None:
    engine = create_engine(load_settings())
    async with engine.connect() as connection:
        await connection.run_sync(_run)
        await connection.commit()
    await engine.dispose()


# Tests pass their own connection in, because they already run inside an event loop.
given = context.config.attributes.get("connection")
if given is not None:
    _run(given)
else:
    asyncio.run(_connect_and_run())
