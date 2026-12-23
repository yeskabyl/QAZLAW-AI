"""The API over real HTTP, with the real database. Act, contract and model are invented.

Two users are at work in most of these tests, because the most important question is what one of them can see
of the other.
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import Any
from uuid import uuid4

import httpx
import pytest
import uvicorn
from sqlalchemy import text

from app.api import access
from app.api.app import create_app
from app.core.container import Container
from app.core.settings import Settings
from app.database.accounts import PostgresAccounts
from app.database.tasks import PostgresTasks
from app.documents.parser import DocumentParser
from app.harness.contracts import TraceSpan
from app.harness.model import ModelCallFailed
from app.harness.supervisor import Workflow
from app.orchestration.workflow import LegalWorkflow
from app.ports import StoreUnavailable
from app.schemas.base import AgentId
from app.schemas.run import Failure, Usage
from app.schemas.state import TaskStatus
from app.security.passwords import hash_password
from app.services import documents as uploads
from app.services.assistant import specialists
from app.services.stores import open_documents, open_tasks
from app.services.tasks import TaskService
from tests.fakes import ScriptedModel
from tests.integration.conftest import service_settings
from tests.integration.test_assistant import AS_OF, Office
from tests.integration.test_documents import CONTRACT, NAME, NUMBER, SECRET
from tests.integration.test_law_import import ACT, FIRST
from tests.integration.test_law_index import KAZAKH, RUSSIAN
from tests.understudy import INVENTED, Understudy

pytestmark = pytest.mark.asyncio(loop_scope="session")

PASSWORD = "an invented password"
QUESTION = {"text": "Когда дают отпуск?", "reply_language": "rus", "as_of": str(AS_OF)}


class Browser:
    """One signed-in browser. It sends the token of its session like the page does."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http

    async def sign_in(self, email: str, password: str = PASSWORD) -> httpx.Response:
        answer = await self.http.post("/api/v1/auth/login", json={"email": email, "password": password})
        if answer.is_success:
            self.http.headers["X-CSRF-Token"] = answer.json()["csrf_token"]
        return answer

    async def ask(self, **changes: object) -> str:
        answer = await self.http.post("/api/v1/chat", json=QUESTION | changes)
        assert answer.status_code == 202, answer.text
        task_id: str = answer.json()["task_id"]
        return task_id

    async def upload(self, data: bytes = CONTRACT, language: str = "rus") -> httpx.Response:
        return await self.http.post(
            "/api/v1/documents/upload",
            files={"file": (f"Договор {NAME}.docx", data)},
            data={"language": language},
        )

    async def get(self, path: str) -> Any:
        answer = await self.http.get(f"/api/v1/{path}")
        assert answer.is_success, answer.text
        return answer.json()

    async def watch(self, task_id: str, until: Callable[[dict[str, Any]], bool] | None = None) -> list[Any]:
        """The live events until the server says that it was the last one, or until enough was seen."""
        seen = []
        async with self.http.stream("GET", f"/api/v1/tasks/{task_id}/events", timeout=20) as stream:
            assert stream.headers["content-type"].startswith("text/event-stream")
            kind = ""
            async for line in stream.aiter_lines():
                if line.startswith("event: "):
                    kind = line.removeprefix("event: ")
                elif line.startswith("data: ") and kind == "task":
                    seen.append(json.loads(line.removeprefix("data: ")))
                    if until and until(seen[-1]):
                        return seen
        assert kind == "end"
        return seen


class Site:
    def __init__(self, office: Office, url: str) -> None:
        self.office = office
        self.url = url
        self.accounts = PostgresAccounts(office.container.sessions)
        self._open: list[httpx.AsyncClient] = []

    def stranger(self) -> Browser:
        http = httpx.AsyncClient(base_url=self.url, timeout=20)
        self._open.append(http)
        return Browser(http)

    async def user(self) -> tuple[Browser, str]:
        email = f"{uuid4().hex}@test.invalid"
        user_id = await self.accounts.add(email, hash_password(PASSWORD))
        browser = self.stranger()
        assert (await browser.sign_in(email)).is_success
        return browser, user_id

    async def close(self) -> None:
        for http in self._open:
            await http.aclose()

    @asynccontextmanager
    async def at_work(self, workflow: Workflow | None = None) -> AsyncIterator[None]:
        law, journal = self.office.library.index, self.office.platform.journal
        contracts = DocumentParser(open_documents(self.office.container))
        async with self.office.worker(workflow or LegalWorkflow(law, journal, contracts, None)):
            yield


@asynccontextmanager
async def serving(settings: Settings) -> AsyncIterator[str]:
    server = uvicorn.Server(uvicorn.Config(create_app(settings), port=0, log_config=None, access_log=False))
    job = asyncio.create_task(server.serve())
    try:
        async with asyncio.timeout(10):
            while not server.started:
                await asyncio.sleep(0.01)
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        with suppress(asyncio.CancelledError):
            await job


@pytest.fixture
async def site(container: Container, tmp_path: Path) -> AsyncIterator[Site]:
    settings = container.settings.model_copy(update={"storage_dir": tmp_path / "documents"})
    office = Office(Container(settings, container.engine, container.sessions, container.redis))
    await office.library.add(FIRST, RUSSIAN, KAZAKH)
    async with serving(settings) as url:
        site = Site(office, url)
        try:
            yield site
        finally:
            await site.close()


def private_routes() -> list[tuple[str, str]]:
    paths = create_app(service_settings()).openapi()["paths"]
    return [
        (method.upper(), re.sub(r"\{(\w+)\}", lambda name: SAMPLES[name[1]], path))
        for path, methods in paths.items()
        for method in methods
        if path.startswith("/api/") and path != "/api/v1/auth/login"
    ]


SAMPLES = {
    "task_id": str(uuid4()),
    "document_id": str(uuid4()),
    "approval_id": str(uuid4()),
    "report_id": "a" * 64,
    "ref": "b" * 64,
}


# --- Signing in ----------------------------------------------------------------------------------------


async def test_no_route_answers_without_a_session(site: Site) -> None:
    routes = private_routes()
    assert len(routes) > 15
    for method, path in routes:
        answer = await site.stranger().http.request(method, path)
        assert (answer.status_code, answer.json()["error"]["code"]) == (401, "not_signed_in"), path


async def test_no_route_changes_anything_without_the_token_of_the_page(site: Site) -> None:
    browser, _ = await site.user()
    del browser.http.headers["X-CSRF-Token"]
    changing = [(method, path) for method, path in private_routes() if method != "GET"]
    assert len(changing) > 6
    for headers in ({}, {"X-CSRF-Token": "wrong"}, {"X-CSRF-Token": "неверно".encode()}):
        for method, path in changing:
            answer = await browser.http.request(method, path, headers=headers)  # type: ignore[arg-type]
            assert (answer.status_code, answer.json()["error"]["code"]) == (403, "wrong_token"), path


async def test_another_site_can_neither_use_a_session_nor_open_one(site: Site) -> None:
    browser, _ = await site.user()
    for origin in ("cross-site", "same-site"):
        headers = {"Sec-Fetch-Site": origin}
        answer = await browser.http.post("/api/v1/chat", json=QUESTION, headers=headers)
        assert answer.json()["error"]["code"] == "foreign_page"
        body = {"email": "a@test.invalid", "password": PASSWORD}
        answer = await browser.http.post("/api/v1/auth/login", json=body, headers=headers)
        assert answer.json()["error"]["code"] == "foreign_page"


async def test_the_cookie_is_out_of_reach_for_scripts_and_other_sites(site: Site) -> None:
    email = "cookie@test.invalid"
    await site.accounts.add(email, hash_password(PASSWORD))
    cookie = (await site.stranger().sign_in(" Cookie@TEST.invalid ")).headers["set-cookie"]
    assert {"HttpOnly", "SameSite=strict", "Path=/"} <= {part.strip() for part in cookie.split(";")}
    settings = site.office.container.settings.model_copy(update={"cookie_secure": True})
    async with serving(settings) as url, httpx.AsyncClient(base_url=url) as http:
        cookie = (await Browser(http).sign_in(email)).headers["set-cookie"]
    assert cookie.startswith("__Host-")
    assert "Secure" in cookie


async def test_a_wrong_password_and_an_unknown_user_look_the_same(site: Site) -> None:
    await site.accounts.add("known@test.invalid", hash_password(PASSWORD))
    wrong = await site.stranger().sign_in("known@test.invalid", "not this one")
    unknown = await site.stranger().sign_in("nobody@test.invalid")
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())
    assert wrong.status_code == 401


async def test_a_session_ends_with_signing_out_a_new_password_a_closed_account_and_its_time(
    site: Site,
) -> None:
    async def ends(end: Callable[[Browser, str], Awaitable[object]]) -> None:
        browser, _ = await site.user()
        email = (await browser.get("auth/me"))["email"]
        cookies = dict(browser.http.cookies)
        await end(browser, email)
        browser.http.cookies.update(cookies)  # somebody kept a copy
        assert (await browser.http.get("/api/v1/auth/me")).status_code == 401

    async def time_passes(browser: Browser, email: str) -> None:
        async with site.office.container.sessions.begin() as session:
            await session.execute(text("UPDATE sessions SET expires_at = now()"))

    await ends(lambda browser, email: browser.http.post("/api/v1/auth/logout"))
    await ends(lambda browser, email: site.accounts.set_password(email, hash_password("another password")))
    await ends(lambda browser, email: site.accounts.set_disabled(email, True))
    await ends(lambda browser, email: browser.sign_in(email))  # the new session replaces the old one
    await ends(time_passes)
    await site.accounts.sweep(datetime.now(UTC))
    assert await sessions_of(site) == 0


async def sessions_of(site: Site) -> int:
    async with site.office.container.sessions() as session:
        return await session.scalar(text("SELECT count(*) FROM sessions")) or 0


async def test_a_closed_account_cannot_sign_in_and_leaves_no_session(site: Site) -> None:
    await site.accounts.add("closed@test.invalid", hash_password(PASSWORD))
    await site.accounts.set_disabled("closed@test.invalid", True)
    refused = await site.stranger().sign_in("closed@test.invalid")
    assert (refused.status_code, refused.json()["error"]["code"]) == (401, "wrong_credentials")
    assert await sessions_of(site) == 0
    await site.accounts.set_disabled("closed@test.invalid", False)
    assert (await site.stranger().sign_in("closed@test.invalid")).is_success


async def test_guessing_a_password_stops_after_ten_attempts(site: Site) -> None:
    await site.accounts.add("target@test.invalid", hash_password(PASSWORD))
    codes = [
        (await site.stranger().sign_in("target@test.invalid", f"guess {number}")).status_code
        for number in range(11)
    ]
    assert codes == [401] * 10 + [429]
    blocked = await site.stranger().sign_in("target@test.invalid")
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["retry-after"]) <= 900


async def test_the_right_password_ends_the_counting(site: Site) -> None:
    await site.accounts.add("forgetful@test.invalid", hash_password(PASSWORD))
    guesses = [*["not this one"] * 9, PASSWORD] * 2
    codes = [
        (await site.stranger().sign_in("forgetful@test.invalid", guess)).status_code for guess in guesses
    ]
    assert codes == [*[401] * 9, 200] * 2


# --- One user and another --------------------------------------------------------------------------------


async def test_nobody_reaches_the_data_of_somebody_else(site: Site) -> None:
    owner, _ = await site.user()
    other, _ = await site.user()
    document = (await owner.upload()).json()["document_id"]
    async with site.at_work():
        task = await owner.ask()
        [*_, view] = await owner.watch(task)
    report = view["report_id"]
    span = {"kind": "tool_call", "name": "x", "started_at": datetime.now(UTC), "agent": AgentId.RETRIEVAL}
    journal = site.office.platform.journal
    ref = await journal.keep(task, "read by an agent")
    await journal.record_span(TraceSpan(span_id=str(uuid4()), task_id=task, input_ref=ref, **span))

    mine = {
        f"documents/{document}",
        f"tasks/{task}",
        f"tasks/{task}/events",
        f"tasks/{task}/trace",
        f"tasks/{task}/contents/{ref}",
        f"reports/{report}",
        f"reports/{report}/markdown",
    }
    for path in mine:
        assert (await owner.http.get(f"/api/v1/{path}")).status_code == 200, path
        assert (await other.http.get(f"/api/v1/{path}")).status_code == 404, path
    changes: list[tuple[str, str, object]] = [
        ("DELETE", f"documents/{document}", None),
        ("POST", f"documents/{document}/analyze", {"reply_language": "rus"}),
        ("POST", f"tasks/{task}/cancel", None),
        ("DELETE", f"tasks/{task}", None),
    ]
    for method, path, body in changes:
        answer = await other.http.request(method, f"/api/v1/{path}", json=body)
        assert (answer.status_code, answer.json()["error"]["code"]) == (404, "not_found"), path
    assert await other.get("documents") == await other.get("tasks") == []
    assert [item["task_id"] for item in await owner.get("tasks")] == [task]
    assert [item["document_id"] for item in await owner.get("documents")] == [document]


async def test_every_route_with_an_id_was_tried_by_a_stranger() -> None:
    """The test above has to grow with the API."""
    names = {value: f"{{{name}}}" for name, value in SAMPLES.items()}
    found = {re.sub("|".join(names), lambda value: names[value[0]], path) for _, path in private_routes()}
    assert {path.removeprefix("/api/v1/") for path in found if "{" in path} == {
        "documents/{document_id}",
        "documents/{document_id}/analyze",
        "tasks/{task_id}",
        "tasks/{task_id}/events",
        "tasks/{task_id}/trace",
        "tasks/{task_id}/contents/{ref}",
        "tasks/{task_id}/cancel",
        "approvals/{approval_id}",  # tried in the test about the approval
        "reports/{report_id}",
        "reports/{report_id}/markdown",
    }


# --- A question -----------------------------------------------------------------------------------------


async def test_a_question_can_be_watched_until_its_report(site: Site) -> None:
    browser, _ = await site.user()
    task_id = await browser.ask()
    is_open = asyncio.Event()

    def goes_on(_: dict[str, Any]) -> bool:
        is_open.set()
        return False

    watching = asyncio.create_task(browser.watch(task_id, until=goes_on))
    await asyncio.wait_for(is_open.wait(), 20)  # the page is open before the work begins
    async with site.at_work():
        views = await watching
    first, last = views[0], views[-1]
    assert (first["status"], first["steps"], first["question"]) == ("queued", [], QUESTION["text"])
    assert last["status"] == "partial"  # no model is connected
    assert [step["agent"] for step in last["steps"]] == ["retrieval"]
    assert last["steps"][0]["outcome"] == "completed"
    assert any(view["active"] == ["retrieval"] for view in views)
    assert last["sources"][0]["article"] == "2"
    assert [view["version"] for view in views] == sorted({view["version"] for view in views})

    report = await browser.get(f"reports/{last['report_id']}")
    assert report["sections"][1]["blocks"][0]["text"] == RUSSIAN["2"]
    file = await browser.http.get(f"/api/v1/reports/{last['report_id']}/markdown")
    assert RUSSIAN["2"] in file.text
    assert file.headers["content-disposition"].startswith('attachment; filename="qazlaw-')


async def test_whoever_lost_the_connection_gets_everything_after_connecting_again(site: Site) -> None:
    browser, _ = await site.user()
    task_id = await browser.ask()
    await browser.watch(task_id, until=lambda view: True)  # the connection breaks after the first event
    async with site.at_work():
        assert await site.office.ends(task_id) is TaskStatus.PARTIAL
    [view] = await browser.watch(task_id)
    assert view["status"] == "partial"
    assert view["report_id"]


async def test_an_open_connection_shows_nothing_more_once_its_session_has_ended(site: Site) -> None:
    browser, _ = await site.user()
    email, task_id, seen = (await browser.get("auth/me"))["email"], await browser.ask(), []
    async with browser.http.stream("GET", f"/api/v1/tasks/{task_id}/events") as stream:
        async for line in stream.aiter_lines():
            if line.startswith("event: "):
                seen.append(line)
                await site.accounts.set_disabled(email, True)
                await TaskService(open_tasks(site.office.container)).cancel(task_id)
    assert seen == ["event: task"]


async def test_a_task_can_be_stopped_and_deleted_with_everything_in_it(site: Site) -> None:
    browser, _ = await site.user()
    task_id = await browser.ask()
    refused = await browser.http.delete(f"/api/v1/tasks/{task_id}")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "still_open")
    assert (await browser.http.post(f"/api/v1/tasks/{task_id}/cancel")).status_code == 202
    assert (await browser.get(f"tasks/{task_id}"))["status"] == "cancelled"
    await site.office.platform.journal.keep(task_id, "x")
    assert (await browser.http.delete(f"/api/v1/tasks/{task_id}")).status_code == 204
    async with site.office.container.sessions() as session:
        for table in ("tasks", "task_events", "contents"):
            assert await session.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table


async def test_limits_for_open_tasks_and_for_a_day(site: Site) -> None:
    browser, _ = await site.user()
    tasks = [await browser.ask() for _ in range(5)]
    sixth = await browser.http.post("/api/v1/chat", json=QUESTION)
    assert (sixth.status_code, sixth.json()["error"]["code"]) == (429, "too_many_open")
    await browser.http.post(f"/api/v1/tasks/{tasks[0]}/cancel")

    async def spend(units: int, ago: timedelta) -> None:
        usage = Usage(input_tokens=units - 500, output_tokens=100)
        await site.office.platform.journal.record_span(
            TraceSpan(
                span_id=str(uuid4()),
                task_id=tasks[1],
                agent=AgentId.LEGAL_ANALYST,
                kind="model_call",
                name="x",
                started_at=datetime.now(UTC) - ago,
                usage=usage,
            )
        )

    most = site.office.container.settings.daily_token_units
    await spend(most, timedelta(days=2))  # long over
    await spend(most - 1, timedelta(hours=2))
    await browser.http.post(f"/api/v1/tasks/{await browser.ask()}/cancel")
    await spend(501, timedelta(0))
    refused = await browser.http.post("/api/v1/chat", json=QUESTION)
    assert (refused.status_code, refused.json()["error"]["code"]) == (429, "daily_limit")
    somebody_else, _ = await site.user()
    await somebody_else.ask()


# --- A contract -----------------------------------------------------------------------------------------


async def test_a_contract_waits_for_its_owner_and_is_then_reviewed(
    site: Site, all_logs: Callable[[], str]
) -> None:
    owner, _ = await site.user()
    other, _ = await site.user()
    uploaded = (await owner.upload()).json()
    assert uploaded["name"] == f"Договор {NAME}.docx"
    model = ScriptedModel(ModelCallFailed(Failure.REFUSED), repeat=True)
    law, journal = site.office.library.index, site.office.platform.journal
    contracts = DocumentParser(open_documents(site.office.container))
    workflow = LegalWorkflow(law, journal, contracts, specialists(law, model, "claude-opus-5-6"))
    body = {"reply_language": "rus", "as_of": str(AS_OF)}
    async with site.at_work(workflow):
        started = await owner.http.post(f"/api/v1/documents/{uploaded['document_id']}/analyze", json=body)
        task_id = started.json()["task_id"]
        [*_, waiting] = await owner.watch(task_id, until=lambda view: view["approval"] is not None)
        path = f"approvals/{waiting['approval']['approval_id']}"
        shown = await owner.get(path)
        assert SECRET in shown["text"]
        assert NAME not in shown["text"]
        assert shown["recipient"] == "Anthropic (Claude API)"
        assert model.requests == []

        for method in ("GET", "POST"):
            answer = await other.http.request(method, f"/api/v1/{path}", json={"approved": True})
            assert answer.status_code == 404
        assert model.requests == []

        assert (await owner.http.post(f"/api/v1/{path}", json={"approved": True})).status_code == 204
        [*_, view] = await owner.watch(task_id)
        again = await owner.http.post(f"/api/v1/{path}", json={"approved": True})
        assert (again.status_code, again.json()["error"]["code"]) == (409, "already_decided")
    assert model.requests
    report = await owner.get(f"reports/{view['report_id']}")
    assert report["clauses"][2]["text"] == f"{NAME} А.М. хранит {SECRET} сведения."
    trace = await owner.get(f"tasks/{task_id}/trace")
    assert {span["kind"] for span in trace["spans"]} >= {"agent_run", "model_call"}
    [question] = view["questions"]
    assert (question["approved"], question["asked_at"] < question["decided_at"]) == (True, True)

    assert (await owner.http.delete(f"/api/v1/documents/{uploaded['document_id']}")).status_code == 204
    assert NAME not in (await owner.http.get(f"/api/v1/reports/{view['report_id']}")).text
    printed = all_logs()
    assert '"route": "/documents/upload"' in printed
    for word in (NAME, SECRET, task_id[:8] + "/", QUESTION["text"]):
        assert str(word) not in printed


async def test_a_review_with_all_agents_shows_only_what_was_checked(site: Site) -> None:
    """The model is played, and one of its quotes is invented. Everything around it is the real platform."""
    owner, _ = await site.user()
    document_id = (await owner.upload()).json()["document_id"]
    model, law = Understudy(), site.office.library.index
    contracts = DocumentParser(open_documents(site.office.container))
    team = specialists(law, model, "claude-opus-5-6")
    seen: list[dict[str, Any]] = []
    async with site.at_work(LegalWorkflow(law, site.office.platform.journal, contracts, team)):
        body = {"reply_language": "rus", "as_of": str(AS_OF)}
        started = await owner.http.post(f"/api/v1/documents/{document_id}/analyze", json=body)
        task_id = started.json()["task_id"]
        [*_, view] = await owner.watch(task_id, until=lambda view: view["approval"] is not None)
        path = f"/api/v1/approvals/{view['approval']['approval_id']}"
        assert (await owner.http.post(path, json={"approved": True})).is_success
        seen = await owner.watch(task_id)

    assert seen[-1]["status"] == "partial"  # one claim is supported only in part
    counted = {status: count for status, count in seen[-1]["statements"].items() if count}
    assert counted == {"verified_fact": 2, "interpretation": 1, "unconfirmed": 1}
    assert {step["agent"] for step in seen[-1]["steps"]} == {agent.value for agent in _REVIEWERS}
    assert any(step["cycle"] == 1 for step in seen[-1]["steps"]), "the invented quote was sent back"

    report = await owner.get(f"reports/{seen[-1]['report_id']}")
    texts = {source["number"]: source["text"] for source in report["sources"]}
    quotes = [quote for statement in report["statements"] for quote in statement["quotes"]]
    assert quotes and all(quote["text"] in texts[quote["source"]] for quote in quotes)
    assert {finding["risk"]["level"] for finding in report["findings"]} == {"high", "medium", "low"}
    named = [
        key for section in report["sections"] for block in section["blocks"] for key in block["finding_ids"]
    ]
    [forgotten] = [item for item in report["findings"] if item["finding_id"] not in named]
    assert all(clause["reviewed"] for clause in report["clauses"])
    markdown = (await owner.http.get(f"/api/v1/reports/{seen[-1]['report_id']}/markdown")).text
    assert INVENTED not in markdown + json.dumps(report, ensure_ascii=False)
    assert forgotten["title"] in markdown, "the author of the text cannot hide a finding"

    sent = "".join(str(request.messages) for request in model.requests)
    assert SECRET in sent and NAME not in sent and NUMBER not in sent
    trace = await owner.get(f"tasks/{task_id}/trace")
    assert len([span for span in trace["spans"] if span["kind"] == "model_call"]) == len(model.requests)
    assert trace["used"]["input_tokens"] == 100 * len(model.requests)


_REVIEWERS = set(AgentId) - {AgentId.LEGAL_ANALYST, AgentId.RETRIEVAL}


async def test_a_file_we_cannot_use_is_refused_with_a_reason_in_the_language_of_the_page(site: Site) -> None:
    browser, _ = await site.user()
    answers = [await browser.upload(b"plain text", language) for language in ("rus", "kaz", "eng")]
    assert {answer.json()["error"]["code"] for answer in answers} == {"file_refused"}
    assert {answer.json()["error"]["reason"] for answer in answers} == {"wrong_type"}
    assert {answer.status_code for answer in answers} == {422}
    assert len({answer.json()["error"]["message"] for answer in answers}) == 3
    nothing = await browser.http.post("/api/v1/documents/upload", data={"language": "rus"})
    assert (nothing.status_code, nothing.json()["error"]["code"]) == (422, "invalid_request")


async def test_an_upload_lies_on_the_disk_only_encrypted(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    def written(*_: object) -> None:
        raise AssertionError("the form was written to a temporary file")

    monkeypatch.setattr(SpooledTemporaryFile, "rollover", written)
    browser, _ = await site.user()
    data = b"%PDF-" + SECRET.encode() * 300_000  # more than the usual megabyte in memory
    assert (await browser.upload(data)).status_code == 201
    [file] = site.office.container.settings.storage_dir.iterdir()
    assert file.stat().st_size > len(data)
    assert SECRET.encode() not in file.read_bytes()


async def test_a_user_can_keep_only_so_many_contracts(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(uploads, "MOST_STORED", 2)
    browser, _ = await site.user()
    first, second, third = [await browser.upload() for _ in range(3)]
    assert (first.status_code, second.status_code) == (201, 201)
    assert (third.status_code, third.json()["error"]["reason"]) == (422, "too_many")
    another, _ = await site.user()
    assert (await another.upload()).status_code == 201
    await browser.http.delete(f"/api/v1/documents/{first.json()['document_id']}")
    assert (await browser.upload()).status_code == 201


# --- What does not fit ------------------------------------------------------------------------------------


async def test_a_user_can_keep_only_so_many_live_connections(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(access, "MOST_LIVE", 2)
    browser, _ = await site.user()
    path = f"/api/v1/tasks/{await browser.ask()}/events"
    async with browser.http.stream("GET", path) as first:
        async with browser.http.stream("GET", path) as second:
            assert (first.status_code, second.status_code) == (200, 200)
            refused = await browser.http.get(path)
            assert (refused.status_code, refused.json()["error"]["code"]) == (429, "too_many_requests")
            assert int(refused.headers["retry-after"]) > 0
            another, _ = await site.user()
            await another.watch(await another.ask(), until=lambda _: True)
        async with asyncio.timeout(10):  # the server notices with its next look that the page is gone
            while (await browser.http.send(browser.http.build_request("GET", path), stream=True)).is_error:
                await asyncio.sleep(0.1)


async def test_a_body_that_never_stops_opening_brackets_is_refused(site: Site) -> None:
    body, kind = "[" * 60_000, {"Content-Type": "application/json"}
    answer = await site.stranger().http.post("/api/v1/auth/login", content=body, headers=kind)
    assert answer.status_code in (400, 422)


async def test_a_body_that_is_too_large_or_of_unknown_length_is_not_read(site: Site) -> None:
    browser, _ = await site.user()
    long = await browser.http.post("/api/v1/chat", json=QUESTION | {"text": "x" * 70_000})
    assert (long.status_code, long.json()["error"]["code"]) == (413, "too_large")
    large = await browser.upload(b"%PDF-" + b"x" * 11 * 1024 * 1024)
    assert (large.status_code, large.json()["error"]["code"]) == (413, "too_large")

    async def pieces() -> AsyncIterator[bytes]:
        yield b"{}"

    unknown = await browser.http.post("/api/v1/chat", content=pieces())
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (411, "length_required")


@pytest.mark.parametrize(
    "change",
    [
        {"text": ""},
        {"text": "тайна" * 1000},
        {"reply_language": "deu"},
        {"as_of": "1990-01-01"},
        {"as_of": str(datetime.now(UTC).date() + timedelta(days=2))},
        {"document_ids": ["x"]},
    ],
)
async def test_a_wrong_request_is_refused_without_repeating_it(site: Site, change: dict[str, Any]) -> None:
    browser, _ = await site.user()
    answer = await browser.http.post("/api/v1/chat", json=QUESTION | change)
    assert (answer.status_code, answer.json()["error"]["code"]) == (422, "invalid_request")
    assert next(iter(change)) in answer.json()["error"]["message"]
    assert "тайна" not in answer.text


async def test_a_database_that_is_away_is_not_an_unexpected_error(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    browser, _ = await site.user()

    async def fails(*_: object) -> None:
        raise StoreUnavailable

    monkeypatch.setattr(PostgresTasks, "owned_by", fails)
    answer = await browser.http.get("/api/v1/tasks")
    assert (answer.status_code, answer.json()["error"]["code"]) == (503, "unavailable")
    monkeypatch.setattr(PostgresTasks, "owned_by", lambda *_: 1 / 0)
    answer = await browser.http.get("/api/v1/tasks")
    assert (answer.status_code, answer.json()["error"]["code"]) == (500, "internal")
    assert "division" not in answer.text


async def test_the_status_says_whether_the_agents_can_work(site: Site) -> None:
    browser, _ = await site.user()
    status = await browser.get("status")
    assert (status["worker"], status["model_provider"]) == ("absent", "Anthropic (Claude API)")
    assert status["laws_checked_at"]
    laws = await browser.get("laws")
    assert [(law["act_id"], law["edition_date"]) for law in laws] == [(ACT.act_id, "2026-01-10")]


async def test_every_answer_tells_the_browser_to_be_careful(site: Site) -> None:
    answer = await site.stranger().http.get("/api/v1/auth/me")
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in answer.headers["content-security-policy"]
