"""Metric 3, legal source freshness: how old is the last check, and does our copy still match the source?

The second question is asked at the source itself, for a few acts that change from day to day. So this
measurement needs a connection. Without one it says so instead of guessing.
"""

import logging
import random
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import date, datetime, timedelta

from app.database.law import PostgresLibrary
from app.evaluation.results import Origin, Result, share_of
from app.knowledge.acts import ACTS, Act
from app.knowledge.library import content_hash
from app.ports import LegalSource, SourceUnavailable
from app.schemas.base import Language

METRIC = "3. Legal source freshness"
_FRESH = timedelta(hours=48)  # the update runs every day, so this forgives one run that was missed
_SAMPLE = 6

type Connect = Callable[[], AbstractAsyncContextManager[LegalSource]]

log = logging.getLogger(__name__)


async def measure_freshness(
    library: PostgresLibrary, connect: Connect, now: datetime, acts: Sequence[Act] = ACTS
) -> list[Result]:
    texts = [(act.act_id, language) for act in acts for language in (Language.RU, Language.KZ)]
    checked_at = {
        (item.act_id, language): item.status_checked_at
        for language in (Language.RU, Language.KZ)
        for item in await library.newest(language, until=date.max)
    }
    fresh = [text in checked_at and now - checked_at[text] <= _FRESH for text in texts]
    count, share = share_of(fresh)
    sample = random.Random(now.toordinal()).sample(texts, min(_SAMPLE, len(texts)))
    what = "texts of acts that were compared with the source in the last 48 hours"
    return [
        Result(metric=METRIC, what=what, origin=Origin.LAW, count=count, share=share, target=1),
        await _compared(library, connect, sample),
    ]


async def _compared(
    library: PostgresLibrary, connect: Connect, texts: Sequence[tuple[str, Language]]
) -> Result:
    what = "our copy holds the edition and the very page that the source shows now"
    same = []
    try:
        async with connect() as source:
            for act_id, language in texts:
                there = await source.current(act_id, language)
                stored = await library.editions(act_id, language)
                ours = {(item.edition_date, item.content_sha256) for item in stored if item.active}
                same.append((there.edition_date, content_hash(there)) in ours)
    except SourceUnavailable:
        log.warning("source_not_available")
        return Result(metric=METRIC, what=what, origin=Origin.SOURCE, needs="a connection to the source")
    count, share = share_of(same)
    return Result(metric=METRIC, what=what, origin=Origin.SOURCE, count=count, share=share, target=1)
