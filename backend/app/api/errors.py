"""One form for all errors: ``{"error": {"code": ..., "message": ...}}``.

The page translates the code, and does not compile without a text for each. The message is for people who use
the API directly. Only ``file_refused`` is explained by the server itself, in the language of the upload.
"""

import logging
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.ports import ConcurrentWrite, StoreUnavailable
from app.schemas.base import NonEmpty, Schema
from app.schemas.contract import Rejection

log = logging.getLogger(__name__)

type ErrorCode = Literal[
    "not_signed_in",
    "wrong_credentials",
    "wrong_token",
    "foreign_page",
    "not_found",
    "method_not_allowed",
    "still_open",
    "already_decided",
    "conflict",
    "length_required",
    "too_large",
    "invalid_request",
    "file_refused",
    "too_many_requests",
    "too_many_open",
    "daily_limit",
    "http_error",
    "internal",
    "unavailable",
]


class Problem(Schema):
    code: ErrorCode
    message: NonEmpty
    reason: Rejection | None = None  # why a file was refused


class ErrorView(Schema):
    error: Problem


ERRORS: dict[int | str, dict[str, Any]] = {
    "default": {"model": ErrorView, "description": "Every error has this form"}
}


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: ErrorCode,
        message: str,
        retry_after_s: int | None = None,
        reason: Rejection | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.problem = Problem(code=code, message=message, reason=reason)
        self.retry_after_s = retry_after_s


def not_found() -> ApiError:
    """Also for things that belong to somebody else: their existence is nobody's business."""
    return ApiError(404, "not_found", "There is no such thing")


def answer(status: int, code: ErrorCode, message: str, retry_after_s: int | None = None) -> JSONResponse:
    return _answer(status, Problem(code=code, message=message), retry_after_s)


def _answer(status: int, problem: Problem, retry_after_s: int | None) -> JSONResponse:
    headers = {"Retry-After": str(retry_after_s)} if retry_after_s else None
    return JSONResponse(ErrorView(error=problem).model_dump(mode="json", exclude_none=True), status, headers)


async def _api_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ApiError)
    return _answer(error.status, error.problem, error.retry_after_s)


async def _invalid(request: Request, error: Exception) -> JSONResponse:
    """Names the wrong fields but does not repeat what was in them."""
    assert isinstance(error, RequestValidationError)
    fields = sorted({".".join(map(str, item["loc"][1:])) or "body" for item in error.errors()})
    return answer(422, "invalid_request", f"Check these fields: {', '.join(fields)}")


async def _http(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)
    codes: dict[int, ErrorCode] = {404: "not_found", 405: "method_not_allowed"}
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
