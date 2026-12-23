"""One form for all errors: ``{"error": {"code": ..., "message": ...}}``.

The page translates the code. The message is for people who use the API directly, except where it says
otherwise.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.ports import ConcurrentWrite, StoreUnavailable

log = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, retry_after_s: int | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after_s = retry_after_s


def not_found() -> ApiError:
    """Also for things that belong to somebody else: their existence is nobody's business."""
    return ApiError(404, "not_found", "There is no such thing")


def answer(status: int, code: str, message: str, retry_after_s: int | None = None) -> JSONResponse:
    headers = {"Retry-After": str(retry_after_s)} if retry_after_s else None
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers)


async def _api_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ApiError)
    return answer(error.status, error.code, error.message, error.retry_after_s)


async def _invalid(request: Request, error: Exception) -> JSONResponse:
    """Names the wrong fields but does not repeat what was in them."""
    assert isinstance(error, RequestValidationError)
    fields = sorted({".".join(map(str, item["loc"][1:])) or "body" for item in error.errors()})
    return answer(422, "invalid_request", f"Check these fields: {', '.join(fields)}")


async def _http(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)
    codes = {404: "not_found", 405: "method_not_allowed"}
    return answer(error.status_code, codes.get(error.status_code, "http_error"), str(error.detail))


async def _unavailable(request: Request, error: Exception) -> JSONResponse:
    log.warning("not_ready", extra={"service": "database"})
    return answer(503, "unavailable", "The database does not answer. Try again in a moment", 5)


async def _conflict(request: Request, error: Exception) -> JSONResponse:
    return answer(409, "conflict", "Something else changed this at the same moment. Load it again")


async def _unexpected(request: Request, error: Exception) -> JSONResponse:
    log.error("unexpected_error", exc_info=error)
    return answer(500, "internal", "Unexpected error")


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(HTTPException, _http)
    app.add_exception_handler(StoreUnavailable, _unavailable)
    app.add_exception_handler(ConcurrentWrite, _conflict)
    app.add_exception_handler(Exception, _unexpected)
