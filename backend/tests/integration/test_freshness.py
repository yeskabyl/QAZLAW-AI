"""The measurement of freshness can fail. The source and the act are invented, the database is real."""

from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta

import pytest

from app.evaluation.freshness import measure_freshness
from app.schemas.base import Language
from tests.integration.test_law_import import ACT, FIRST, SECOND, TEXTS, World, world

pytestmark = pytest.mark.asyncio(loop_scope="session")
__all__ = ["world"]  # a fixture

NEVER_IMPORTED = ACT.__class__(
    act_id="T0000000002",
    applies_since=date(2020, 1, 1),
    basis="Invented for this test.",
    article="1",
    quote="вводится в действие",
)


async def shares(world: World, days_later: int = 0) -> list[float | None]:
    now = datetime.now(UTC) + timedelta(days=days_later)
    results = await measure_freshness(world.library, lambda: nullcontext(world.site), now, [ACT])
    return [item.share for item in results]


async def test_a_copy_that_was_just_compared_is_fresh_and_grows_old(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    assert await shares(world) == [1, 1]
    assert await shares(world, days_later=3) == [0, 1]


async def test_a_newer_page_at_the_source_is_noticed(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    world.site.add(SECOND, TEXTS | {"2": "Другой текст."}, only=Language.KZ)
    assert await shares(world) == [1, 0.5]
    # The same day and another text: the publisher corrected the page without a new edition.
    world.site.add(FIRST, TEXTS | {"2": "Исправленный текст."}, only=Language.RU)
    assert await shares(world) == [1, 0]


async def test_a_text_that_we_replaced_is_not_our_copy_any_more(world: World) -> None:
    for texts in (TEXTS, TEXTS | {"2": "Исправленный текст."}):
        world.site.add(FIRST, texts)
        await world.update()
    assert await shares(world) == [1, 1]
    world.site.add(FIRST, TEXTS)  # the publisher takes the correction back
    assert await shares(world) == [1, 0]


async def test_an_act_that_is_missing_in_our_copy_is_not_fresh(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    now = datetime.now(UTC)
    known, _ = await measure_freshness(
        world.library, lambda: nullcontext(world.site), now, [ACT, NEVER_IMPORTED]
    )
    assert (known.count, known.share, known.verdict) == (4, 0.5, "MISSED")


async def test_without_the_source_nothing_is_claimed_about_it(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    world.site.down = {Language.RU, Language.KZ}
    _, compared = await measure_freshness(
        world.library, lambda: nullcontext(world.site), datetime.now(UTC), [ACT]
    )
    assert (compared.share, compared.needs) == (None, "a connection to the source")
