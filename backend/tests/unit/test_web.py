"""Serving the page. The pages are invented; the real ones are built by Next.js."""

import base64
import hashlib
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from app.api.app import create_app
from app.api.web import policy_for
from tests.integration.conftest import service_settings

START = b'<script src="/_next/static/a1.js"></script><script>start()</script><script id="d">data()</script>'


def allowed(script: bytes) -> str:
    return f"'sha256-{base64.b64encode(hashlib.sha256(script).digest()).decode()}'"


def test_a_page_may_run_its_own_small_scripts_and_no_others() -> None:
    [script_rule] = [rule for rule in policy_for(START).split("; ") if rule.startswith("script-src")]
    assert set(script_rule.split()[1:]) == {"'self'", allowed(b"start()"), allowed(b"data()")}


def test_a_page_may_not_load_or_send_anything_elsewhere() -> None:
    rules = dict(rule.split(" ", 1) for rule in policy_for(b"<p>text</p>").split("; "))
    assert rules.pop("default-src") == rules.pop("base-uri") == rules.pop("frame-ancestors") == "'none'"
    assert set(rules.values()) == {"'self'"}


@pytest.fixture
async def visitor(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    for name, content in {
        "index.html": START,
        "task/index.html": b"<script>task()</script>",
        "task/__next.task.__PAGE__.txt": b'["/_next/static/a1.js"]',
        "404.html": b"<p>There is no such page</p><script>missing()</script>",
        "_next/static/a1.js": b"start = 1",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(content)
    transport = httpx.ASGITransport(create_app(service_settings(web_dir=tmp_path)))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_every_page_has_its_own_policy_and_is_checked_for_changes(visitor: httpx.AsyncClient) -> None:
    for path, script in {"/": b"start()", "/task/?id=1": b"task()"}.items():
        answer = await visitor.get(path)
        assert answer.status_code == 200
        assert allowed(script) in answer.headers["content-security-policy"]
        assert answer.headers["cache-control"] == "no-cache"
        assert answer.headers["x-content-type-options"] == "nosniff"


async def test_a_file_with_a_hash_in_its_name_is_kept_by_the_browser(visitor: httpx.AsyncClient) -> None:
    answer = await visitor.get("/_next/static/a1.js")
    assert "immutable" in answer.headers["cache-control"]
    assert "immutable" not in (await visitor.get("/_next/static/gone.js")).headers.get("cache-control", "")


async def test_a_file_without_a_hash_is_asked_for_again_every_time(visitor: httpx.AsyncClient) -> None:
    """It names the scripts of its build. After an update an old one would lead to an empty page."""
    content = await visitor.get("/task/__next.task.__PAGE__.txt")
    assert (content.status_code, content.headers["cache-control"]) == (200, "no-cache")
    again = await visitor.get(
        "/task/__next.task.__PAGE__.txt", headers={"If-None-Match": content.headers["etag"]}
    )
    assert (again.status_code, again.headers["cache-control"]) == (304, "no-cache")


async def test_the_page_does_not_hide_the_errors_of_the_api(visitor: httpx.AsyncClient) -> None:
    missing = await visitor.get("/nothing-here")
    assert (missing.status_code, missing.text[:28]) == (404, "<p>There is no such page</p>")
    assert allowed(b"missing()") in missing.headers["content-security-policy"]
    outside = await visitor.get("/..%2f..%2fpyproject.toml")
    assert outside.status_code == 404


async def test_the_description_of_the_api_exists_only_outside_production() -> None:
    for environment, status in (("development", 200), ("production", 404)):
        settings = service_settings(environment=environment, cookie_secure=True, web_dir=Path("nowhere"))
        transport = httpx.ASGITransport(create_app(settings))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            page = await client.get("/api/docs")
            assert (page.status_code, (await client.get("/api/openapi.json")).status_code) == (status, status)
            assert ("cdn.jsdelivr.net" in page.headers["content-security-policy"]) == (status == 200)
