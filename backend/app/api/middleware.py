"""Around every request: the access log, a limit for its size, and headers that protect the browser.

Plain ASGI, because the helper class of Starlette puts a queue between the live events and the browser.
"""

import logging
import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import answer

log = logging.getLogger(__name__)

_SMALL_BODY = 64 * 1024
_ONLY_READS = frozenset({"GET", "HEAD", "OPTIONS"})


class AccessLog:
    """Logs the route pattern and not the URL, which can contain identifiers and search text."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started, status = time.perf_counter(), 500

        async def note(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self._app(scope, receive, note)
        finally:
            route = getattr(scope.get("route"), "path", "unmatched")
            if not route.startswith("/health"):
                log.info(
                    "request",
                    extra={
                        "method": scope["method"],
                        "route": route,
                        "http_status": status,
                        "duration_ms": round((time.perf_counter() - started) * 1000),
                    },
                )


class BodyLimit:
    """Refuses a body that is too large before anything reads it.

    The server itself makes sure that no body is longer than its declared length.
    """

    def __init__(self, app: ASGIApp, upload_path: str, upload_bytes: int) -> None:
        self._app = app
        self._upload_path = upload_path
        self._upload_bytes = upload_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in _ONLY_READS:
            headers = Headers(scope=scope)
            most = self._upload_bytes if scope["path"] == self._upload_path else _SMALL_BODY
            if "transfer-encoding" in headers:
                refusal = answer(411, "length_required", "Send the length of the body")
                await refusal(scope, receive, send)
                return
            if int(headers.get("content-length", "0")) > most:
                refusal = answer(413, "too_large", f"At most {most} bytes are accepted here")
                await refusal(scope, receive, send)
                return
        await self._app(scope, receive, send)


class SafeHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def add(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Cross-Origin-Opener-Policy"] = "same-origin"
                headers["Cross-Origin-Resource-Policy"] = "same-origin"
                headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
                if scope["path"].startswith("/api/"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self._app(scope, receive, add if scope["type"] == "http" else send)
