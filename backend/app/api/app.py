"""The web application: routes, errors and the access log."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.core import heartbeat
from app.core.container import Container, open_container
from app.core.settings import Settings
from app.database.engine import is_migrated
from app.schemas.base import Schema

log = logging.getLogger(__name__)

health = APIRouter(prefix="/health", tags=["health"])


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]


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


async def _access_log(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Log the route pattern and not the URL, which can contain identifiers and search text."""
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        route = getattr(request.scope.get("route"), "path", "unmatched")
        if not route.startswith("/health"):
            log.info(
                "request",
                extra={
                    "method": request.method,
                    "route": route,
                    "http_status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                },
            )


async def _unexpected_error(request: Request, error: Exception) -> JSONResponse:
    log.error("unexpected_error", exc_info=error)
    return JSONResponse({"error": {"code": "internal", "message": "Unexpected error"}}, status_code=500)


def create_app(settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_container(settings) as container:
            app.state.container = container
            log.info("api_started")
            yield

    open_docs = settings.environment != "production"
    app = FastAPI(
        title="QAZLAW AI",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs" if open_docs else None,
        openapi_url="/api/openapi.json" if open_docs else None,
        redoc_url=None,
    )
    app.middleware("http")(_access_log)
    app.add_exception_handler(Exception, _unexpected_error)
    app.include_router(health)
    return app
