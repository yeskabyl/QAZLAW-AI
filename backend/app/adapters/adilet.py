"""Client for adilet.zan.kz that stays within the limits the site sets for robots.

It sends one request at a time with a pause after each, and it reads robots.txt first. If a path it
needs is no longer open to robots, the import stops.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.adapters.robots import RobotRules
from app.adapters.tls import context_for
from app.knowledge.adilet import (
    SITE,
    document_from_record,
    editions_from_rows,
    first_published,
    law_id,
)
from app.knowledge.source import SourceDocument, SourceEdition
from app.ports import SourceUnavailable
from app.schemas.base import Language

_PAUSE_S = 1.0
_TIMEOUT_S = 60
_ATTEMPTS = 4
_LONGEST_WAIT_S = 60
_WORTH_REPEATING = frozenset({429, 500, 502, 503, 504})
_MAX_BYTES = 30_000_000  # the longest act, the Tax Code, is about 6 MB
_ALL_AT_ONCE = 500  # the page size that the site's own pages use

_log = logging.getLogger(__name__)


@asynccontextmanager
async def open_adilet(user_agent: str, pause_s: float = _PAUSE_S) -> AsyncIterator["AdiletSource"]:
    headers = {"User-Agent": user_agent, "Accept": "application/json"}
    try:
        verified = await asyncio.to_thread(context_for, urlsplit(SITE).netloc)
    except (OSError, httpx.HTTPError) as error:  # certificate errors are a kind of OSError
        raise SourceUnavailable(f"no verified connection to {SITE}: {error}") from error
    async with httpx.AsyncClient(
        base_url=SITE, headers=headers, timeout=_TIMEOUT_S, verify=verified
    ) as client:
        yield AdiletSource(client, pause_s)


class AdiletSource:
    """Implements ``LegalSource``. Any answer but the expected one raises ``SourceUnavailable``."""

    def __init__(self, client: httpx.AsyncClient, pause_s: float = _PAUSE_S) -> None:
        self._client = client
        self._pause_s = pause_s
        self._one_at_a_time = asyncio.Lock()
        self._rules: RobotRules | None = None

    async def current(self, act_id: str, language: Language) -> SourceDocument:
        found = await self._document(f"/api/documents/by-ngr/{act_id}?language={language}")
        if (found.act_id, found.language) != (act_id, language):
            raise SourceUnavailable(f"asked for {act_id} in {language}, got {found.act_id}, {found.language}")
        return found

    async def fetch(self, document_id: str) -> SourceDocument:
        found = await self._document(f"/api/documents/{document_id}")
        if found.document_id != document_id:
            raise SourceUnavailable(f"asked for document {document_id}, got {found.document_id}")
        return found

    async def editions(self, document_id: str) -> tuple[SourceEdition, ...]:
        path = f"/api/documents/{document_id}/versions?page=1&page_size={_ALL_AT_ONCE}"
        answer = await self._json(path)
        try:
            rows = answer["versions"]
            if len(rows) < int(answer["total_count"]):
                raise SourceUnavailable(f"the list of editions of {document_id} is incomplete")
            return editions_from_rows(rows)
        except (KeyError, TypeError, ValueError) as error:
            raise SourceUnavailable(f"the list of editions of {document_id} has a new format") from error

    async def published(self, number: str, adopted: date) -> date | None:
        path = f"/api/documents/by-ngr/{law_id(number, adopted)}?language={Language.RU}"
        answer = await self._json(path)
        try:
            return first_published(answer["document"], adopted)
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise SourceUnavailable(f"{path} has a new format") from error

    async def _document(self, path: str) -> SourceDocument:
        answer = await self._json(path)
        try:
            return document_from_record(answer["document"], retrieved_at=datetime.now(UTC))
        except (KeyError, TypeError, ValueError) as error:  # a failed validation is a ValueError
            raise SourceUnavailable(f"{path} has a new format") from error

    async def _json(self, path: str) -> Mapping[str, Any]:
        async with self._one_at_a_time:
            if self._rules is None:
                self._rules = RobotRules((await self._get("/robots.txt")).decode("utf-8", "replace"))
            if not self._rules.allows(path):
                raise SourceUnavailable(f"robots.txt does not allow {path}")
            body = await self._get(path)
        try:
            answer = json.loads(body)
        except ValueError as error:
            raise SourceUnavailable(f"{path} did not answer with JSON") from error
        if not isinstance(answer, dict):
            raise SourceUnavailable(f"{path} has a new format")
        return answer

    async def _get(self, path: str) -> bytes:
        problem = ""
        for attempt in range(1, _ATTEMPTS + 1):
            wait_s = self._pause_s
            try:
                async with self._client.stream("GET", path) as response:
                    if response.status_code == httpx.codes.OK:
                        return await _read(response, path)
                    problem = f"HTTP {response.status_code}"
                    if response.status_code not in _WORTH_REPEATING:
                        break
                    wait_s = _wait_asked_for(response) or self._pause_s * 2**attempt
            except httpx.TransportError as error:
                problem = type(error).__name__
                wait_s = self._pause_s * 2**attempt
            finally:
                await asyncio.sleep(min(wait_s, _LONGEST_WAIT_S))
            _log.warning("the legal source did not answer", extra={"attempt": attempt, "outcome": problem})
        raise SourceUnavailable(f"{path}: {problem}")


async def _read(response: httpx.Response, path: str) -> bytes:
    parts, size = [], 0
    async for part in response.aiter_bytes():
        size += len(part)
        if size > _MAX_BYTES:
            raise SourceUnavailable(f"{path} is longer than {_MAX_BYTES} bytes")
        parts.append(part)
    return b"".join(parts)


def _wait_asked_for(response: httpx.Response) -> float | None:
    """The header Retry-After: a number of seconds or a date."""
    value = response.headers.get("Retry-After", "")
    if value.isdigit():
        return float(value)
    try:
        return max(0.0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError):
        return None
