"""The web application: puts routes, protection and the page together."""

import asyncio
import logging
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, Response
from redis.asyncio import Redis

from app.api.access import ContainerDep, auth, signed_in
from app.api.documents import documents
from app.api.errors import ERRORS, add_error_handlers
from app.api.middleware import AccessLog, BodyLimit, SafeHeaders
from app.api.reports import platform, reports
from app.api.tasks import approvals, chat, tasks
from app.api.web import OPENAPI, WebPage, handbook
from app.core import heartbeat
from app.core.container import open_container
from app.core.settings import Settings
from app.database.engine import is_migrated
from app.schemas.base import Schema
from app.security.limits import Limiter

log = logging.getLogger(__name__)

_FORM_AROUND_A_FILE = 64 * 1024  # bytes

health = APIRouter(prefix="/health", tags=["health"])


class Readiness(Schema):
    status: Literal["ready", "not_ready"]
    database: bool
    redis: bool


@health.get("/live")
async def live() -> dict[str, str]:
    """The process answers. Says nothing about the database."""
    return {"status": "ok"}


async def _works(check: Callable[[], Awaitable[object]], name: str) -> bool:
    try:
        async with asyncio.timeout(3):
            return bool(await check())
    except Exception:
        log.warning("not_ready", extra={"service": name}, exc_info=True)
        return False


async def _redis_answers(redis: Redis) -> bool:
    await redis.exists(heartbeat.KEY)
    return True


@health.get("/ready")
async def ready(response: Response, container: ContainerDep) -> Readiness:
    """The database answers and has the tables of this version, and Redis answers."""
    database, redis = await asyncio.gather(
        _works(lambda: is_migrated(container.engine), "database"),
        _works(lambda: _redis_answers(container.redis), "redis"),
    )
    if not (database and redis):
        response.status_code = 503
    return Readiness(status="ready" if database and redis else "not_ready", database=database, redis=redis)


def create_app(settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_container(settings) as container:
            app.state.container = container
            app.state.limiter = Limiter(container.redis)
            app.state.live = Counter[str]()
            log.info("api_started")
            yield

    open_docs = settings.environment != "production"
    app = FastAPI(
        title="QAZLAW AI",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,  # our own page, see web.py
        openapi_url=OPENAPI if open_docs else None,
        redoc_url=None,
    )
    if open_docs:
        app.include_router(handbook)
    app.include_router(health)
    app.include_router(auth, prefix="/api/v1", responses=ERRORS)
    # The session is checked for the whole router, so a new route cannot forget it.
    private = APIRouter(prefix="/api/v1", dependencies=[Depends(signed_in)], responses=ERRORS)
    for router in (chat, documents, tasks, approvals, reports, platform):
        private.include_router(router)
    app.include_router(private)
    if (settings.web_dir / "index.html").is_file():
        app.mount("/", WebPage(settings.web_dir), name="web")

    add_error_handlers(app)
    upload_bytes = settings.max_upload_mb * 1024 * 1024 + _FORM_AROUND_A_FILE
    app.add_middleware(BodyLimit, upload_path="/api/v1/documents/upload", upload_bytes=upload_bytes)
    app.add_middleware(AccessLog)
    app.add_middleware(SafeHeaders)
    return app
