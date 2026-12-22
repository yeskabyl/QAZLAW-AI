"""The source rules, tested on the real edition list of the Labour Code (K1500000414)."""

import json
from datetime import date
from pathlib import Path

import pytest

from app.knowledge.adilet import edition_from_row, parse_source_date, records_for, status_from_code
from app.knowledge.source import SourceEdition
from app.schemas.legal import ActStatus

FIXTURE = Path(__file__).parents[1] / "fixtures" / "adilet_versions_K1500000414.json"


@pytest.fixture(scope="module")
def labour_code() -> list[SourceEdition]:
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))["versions"]
    return [edition_from_row(row) for row in rows]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2015-11-22T18:00:00.000Z", date(2015, 11, 23)),  # the Labour Code was adopted on 23 November 2015
        ("2026-06-30T18:00:00.000Z", date(2026, 7, 1)),  # after the move to UTC+5 the offset is still +6
    ],
)
def test_midnight_at_utc_plus_6_is_a_calendar_date(raw: str, expected: date) -> None:
    assert parse_source_date(raw) == expected


@pytest.mark.parametrize("raw", ["2026-06-30T19:00:00.000Z", "2026-06-30T18:00:00", "30.06.2026"])
def test_an_unexpected_date_format_is_an_error_and_not_a_guess(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_source_date(raw)


def test_every_real_edition_date_follows_the_rule(labour_code: list[SourceEdition]) -> None:
    assert len(labour_code) == 102
    assert len({edition.edition_date for edition in labour_code}) == 89
    assert {edition.status for edition in labour_code} == {ActStatus.IN_FORCE}


def test_only_known_codes_mean_in_force() -> None:
    assert status_from_code("yts") is ActStatus.REPEALED
    assert status_from_code("stp") is ActStatus.TERMINATED
    assert status_from_code("something-new") is ActStatus.UNKNOWN
    assert status_from_code(None) is ActStatus.UNKNOWN


def test_the_current_record_wins_among_records_with_one_date(labour_code: list[SourceEdition]) -> None:
    same_date = [edition for edition in labour_code if edition.edition_date == date(2026, 9, 6)]
    assert len(same_date) == 6

    chosen = records_for(labour_code, date(2026, 12, 23))

    assert [edition.is_current for edition in chosen] == [True]
    assert chosen[0].edition_date == date(2026, 9, 6)


def test_a_past_date_gets_the_edition_of_that_time(labour_code: list[SourceEdition]) -> None:
    assert {edition.edition_date for edition in records_for(labour_code, date(2026, 8, 12))} == {
        date(2026, 8, 4)
    }
    assert {edition.edition_date for edition in records_for(labour_code, date(2026, 8, 13))} == {
        date(2026, 8, 13)
    }


def test_unmarked_records_with_one_date_are_all_returned(labour_code: list[SourceEdition]) -> None:
    assert len(records_for(labour_code, date(2026, 8, 13))) == 2


def test_nothing_applied_before_the_first_edition(labour_code: list[SourceEdition]) -> None:
    assert records_for(labour_code, date(2015, 11, 22)) == ()
