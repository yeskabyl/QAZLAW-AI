"""The client for adilet.zan.kz against a stand-in for the site."""

import json
from collections.abc import Callable
from datetime import date

import httpx
import pytest

from app.adapters import adilet
from app.adapters.adilet import AdiletSource
from app.adapters.robots import RobotRules
from app.knowledge.adilet import SITE
from app.ports import SourceUnavailable
from app.schemas.base import Language

DOCUMENT = "4ec268d5-a910-4933-8ac3-4995afabbfc1"
ROBOTS = """
User-agent: *
Disallow: /api/
Allow: /api/documents/
Disallow: /api/documents/search
Disallow: /*.pdf$
"""


def record(**changes: object) -> dict[str, object]:
    """The fields we use, in the source's own form. The act is invented."""
    fields: dict[str, object] = {
        "id": DOCUMENT,
        "group_number": "T0000000001",
        "language": "rus",
        "status": "upd",
        "end_date": "2026-06-30T18:00:00.000Z",
        "title_ru": "О вымышленном",
        "official_name": "Закон от 5 мая 2020 года № 1.",
        "adoption_number": "1",
        "document_type_name_ru": "Закон",
        "document_type_name_kz": "Заң",
        "text_content": "<article></article>",
        "title_kz": "ignored",
    }
    return {"document": fields | changes}


def source(answer: Callable[[httpx.Request], httpx.Response], robots: str = ROBOTS) -> AdiletSource:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=robots) if request.url.path == "/robots.txt" else answer(request)

    client = httpx.AsyncClient(base_url=SITE, transport=httpx.MockTransport(handle))
    return AdiletSource(client, pause_s=0)


def always(status: int = 200, **kwargs: object) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(status, **kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        ("/api/documents/by-ngr/K1500000414?language=rus", True),  # the longest rule wins
        ("/api/users", False),
        ("/api/documents/search?q=1", False),
        ("/files/act.pdf", False),
        ("/files/act.pdf?page=1", True),  # the dollar sign means the end of the address
        ("/rus/docs/K1500000414", True),
    ],
)
def test_robot_rules_are_read_like_search_engines_do(path: str, allowed: bool) -> None:
    assert RobotRules(ROBOTS).allows(path) is allowed


@pytest.mark.parametrize(
    ("rule", "path", "closed"),
    [
        ("/a*b*c", "/a-b-c-d", True),
        ("/a*b*c", "/a-c-b", False),
        ("/a*b*c$", "/a-b-c-d", False),
        ("/a*b*c$", "/a-b-c-d-c", True),
        ("/ab*ab$", "/ab", False),  # one "ab" cannot be the beginning and the end
        ("/ab*ab$", "/abab", True),
        ("/a$", "/a", True),
        ("/a$", "/a/b", False),
        ("*.pdf", "/files/act.pdf?page=1", True),
        ("/a.b", "/a-b", False),  # a point is a point
    ],
)
def test_a_star_stands_for_anything_and_a_dollar_for_the_end(rule: str, path: str, closed: bool) -> None:
    assert RobotRules(f"User-agent: *\nDisallow: {rule}").allows(path) is not closed


async def test_a_path_that_is_closed_to_robots_is_never_requested() -> None:
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(200, json=record())

    closed = source(answer, robots="User-agent: *\nDisallow: /api/")
    with pytest.raises(SourceUnavailable, match=r"robots\.txt"):
        await closed.fetch(DOCUMENT)
    assert asked == []


async def test_a_record_becomes_a_document() -> None:
    document = await source(always(json=record())).current("T0000000001", Language.RU)
    assert document.edition_date.isoformat() == "2026-07-01"
    assert document.adoption_date and document.adoption_date.isoformat() == "2020-05-05"
    assert str(document.source_url) == f"{SITE}/rus/docs/T0000000001"


async def test_another_act_or_language_than_asked_for_is_refused() -> None:
    wrong = source(always(json=record(language="kaz")))
    with pytest.raises(SourceUnavailable, match="asked for"):
        await wrong.current("T0000000001", Language.RU)
    with pytest.raises(SourceUnavailable, match="asked for"):
        await wrong.fetch("00000000-0000-0000-0000-000000000000")


@pytest.mark.parametrize(
    "answer",
    [
        always(404),
        always(text="<html>maintenance</html>"),
        always(json=[]),
        always(json={"document": {"id": DOCUMENT}}),
        always(json=record(end_date="01.07.2026")),
    ],
    ids=["missing", "not-json", "a-list", "fields-missing", "new-date-format"],
)
async def test_an_unexpected_answer_is_an_error_and_not_partial_data(
    answer: Callable[[httpx.Request], httpx.Response],
) -> None:
    with pytest.raises(SourceUnavailable):
        await source(answer).fetch(DOCUMENT)


async def test_a_busy_site_is_asked_again_and_then_left_alone() -> None:
    answers = [httpx.Response(503), httpx.Response(429, headers={"Retry-After": "0"})]
    recovering = source(lambda _: answers.pop(0) if answers else httpx.Response(200, json=record()))
    assert (await recovering.fetch(DOCUMENT)).document_id == DOCUMENT

    calls = []

    def down(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("no answer")

    with pytest.raises(SourceUnavailable, match="ConnectError"):
        await source(down).fetch(DOCUMENT)
    assert len(calls) == 4


async def test_the_site_gets_a_pause_after_every_request(monkeypatch: pytest.MonkeyPatch) -> None:
    pauses: list[float] = []

    async def note(seconds: float) -> None:
        pauses.append(seconds)

    polite = source(always(json=record()))
    polite._pause_s = 1.0
    monkeypatch.setattr("app.adapters.adilet.asyncio.sleep", note)
    await polite.fetch(DOCUMENT)
    await polite.fetch(DOCUMENT)
    assert pauses == [1.0, 1.0, 1.0]  # robots.txt and two documents


async def test_an_endless_answer_is_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adilet, "_MAX_BYTES", 1000)
    with pytest.raises(SourceUnavailable, match="longer than"):
        await source(always(content=b"x" * 5000)).fetch(DOCUMENT)


async def test_the_day_of_publication_is_read_from_the_record_of_the_law() -> None:
    law = record(
        official_name="Закон Республики Казахстан от 14 июля 2026 года № 350-VIII ЗРК.",
        publication_reference='газета "Егемен Қазақстан", №130 (31361) 15.07.2026 г.',
    )
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, json=law)

    assert await source(answer).published("350-VIII", date(2026, 7, 14)) == date(2026, 7, 15)
    assert asked == [f"{SITE}/api/documents/by-ngr/Z2600000350?language=rus"]
    with pytest.raises(SourceUnavailable):
        await source(always(json={"document": None})).published("350-VIII", date(2026, 7, 14))


async def test_backups_are_left_out_and_an_incomplete_list_is_refused() -> None:
    def row(status: str, day: str) -> dict[str, object]:
        return {
            "document_id": DOCUMENT,
            "revision_date": f"{day}T18:00:00.000Z",
            "is_current": False,
            "status": status,
        }

    rows = [row("upd", "2026-01-01"), row("bak", "2026-02-01"), row("bак", "2026-03-01")]
    complete = json.dumps({"versions": rows, "total_count": 3})
    editions = await source(always(text=complete)).editions(DOCUMENT)
    assert [edition.edition_date.isoformat() for edition in editions] == ["2026-01-02"]

    incomplete = json.dumps({"versions": rows, "total_count": 4})
    with pytest.raises(SourceUnavailable, match="incomplete"):
        await source(always(text=incomplete)).editions(DOCUMENT)
