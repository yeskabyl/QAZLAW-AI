"""The web page: files that Next.js has built. Serving them from here gives one origin for everything.

So no other site has to be trusted, and the cookie never leaves it. In development there is also a page that
describes the API.
"""

import base64
import hashlib
import os
import re
from pathlib import Path

from fastapi import APIRouter
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse
from starlette.responses import FileResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

OPENAPI = "/api/openapi.json"

_HANDBOOK_POLICY = (
    "default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; connect-src 'self'; "
    "style-src 'unsafe-inline' https://cdn.jsdelivr.net; img-src data: https://fastapi.tiangolo.com; "
    "frame-ancestors 'none'"
)
_INLINE_SCRIPT = re.compile(rb"<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>", re.DOTALL)


handbook = APIRouter(include_in_schema=False)


@handbook.get("/api/docs")
async def description_of_the_api() -> HTMLResponse:
    """Its scripts come from another server, so production does not have this page."""
    page = get_swagger_ui_html(openapi_url=OPENAPI, title="QAZLAW AI: API")
    page.headers["Content-Security-Policy"] = _HANDBOOK_POLICY
    return page


def policy_for(page: bytes) -> str:
    """What this page may load and run. Its own small scripts are allowed by their hash, others are not."""
    digests = {hashlib.sha256(script).digest() for script in _INLINE_SCRIPT.findall(page) if script}
    allowed = "".join(f" 'sha256-{base64.b64encode(digest).decode()}'" for digest in sorted(digests))
    return (
        f"default-src 'none'; script-src 'self'{allowed}; style-src 'self'; img-src 'self'; font-src 'self'; "
        "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    )


class WebPage(StaticFiles):
    def __init__(self, folder: Path) -> None:
        super().__init__(directory=folder, html=True)
        self._policies = {path.resolve(): policy_for(path.read_bytes()) for path in folder.rglob("*.html")}

    def file_response(self, full_path: str, *args: object, **options: object) -> Response:  # type: ignore[override]
        response = super().file_response(full_path, *args, **options)  # type: ignore[arg-type]
        self._let_load(response, full_path)
        return response

    def _let_load(self, response: Response, path: str | os.PathLike[str]) -> None:
        if policy := self._policies.get(Path(path).resolve()):
            response.headers["Content-Security-Policy"] = policy

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 404 and isinstance(response, FileResponse):
            self._let_load(response, response.path)  # Starlette sends this page without `file_response`
        has_hash = path.replace("\\", "/").startswith("_next/static/") and response.status_code == 200
        # Other files belong to one build. An old one would ask for scripts that no longer exist.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if has_hash else "no-cache"
        return response
