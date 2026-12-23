"""Texts that were made to be slow must not keep a worker busy.

The time of a careless rule grows with the square of the length of a text, or much faster. A contract can have
120,000 characters, so that means minutes or hours, and while a regular expression works, the whole process
stands still. Every text here did that to an earlier version of the code. They are read in other processes,
because one that hangs can only be killed.
"""

import multiprocessing
import time
from collections.abc import Callable, Iterator, Sequence
from itertools import chain, cycle, islice

import pytest

from app.adapters.robots import RobotRules
from app.documents.clauses import split
from app.documents.masking import mask
from app.documents.process import ReadLine
from app.knowledge.references import provisions
from app.orchestration.markdown import escaped
from app.orchestration.remarks import in_contract
from app.schemas.contract import Clause
from app.schemas.report import mentions, unbacked

LENGTH = 120_000  # characters, as long as a contract may be
ENOUGH_S = 6.0  # of computing. Waiting for a free processor on a busy computer does not count
KILLED_AFTER_S = 60.0


def repeated(unit: str, length: int = LENGTH) -> str:
    return "".join(islice(cycle(unit), length))


def numbered(pattern: str) -> str:
    """A different name every time."""
    names = ("".join(chr(ord("а") + int(digit)) for digit in str(number)) for number in range(LENGTH))
    texts = (pattern.replace("%", name.capitalize()) for name in names)
    return "".join(islice(chain.from_iterable(texts), LENGTH // 2))


# A company with more than a thousand words in its name, all the same but the last.
_WORDS = "а " * 99
LONGEST_NAME = f"«{_WORDS}{f'«{_WORDS}»{_WORDS}' * 5}б»"


def mask_one(text: str) -> object:
    return mask([text])


def mask_many(text: str) -> object:
    return mask([text[start : start + 50] for start in range(0, len(text), 50)])


def split_lines(text: str) -> object:
    return split([ReadLine(text=line, wraps=True) for line in text.split("\n") if line])


def split_columns(text: str) -> object:
    return split([ReadLine(text=line, column=1 + at % 2) for at, line in enumerate(text.split("\n")) if line])


def remarks_about(text: str) -> object:
    return in_contract([Clause(clause_id="k1", number="1", text=text, start=0, end=len(text))])


def only_from_the_text(text: str) -> object:
    return unbacked(text, (), (text,))


def robots(stars: str) -> object:
    return RobotRules(f"User-agent: *\nDisallow: /{stars[:60]}b").allows(f"/{'a' * 200}")


# Masking looks for the most, so an ordinary text of full length takes a second or two there. Half of it is
# enough to see the difference.
CASES: Sequence[tuple[Callable[[str], object], str]] = (
    *((mask_one, repeated(unit, LENGTH // 2)) for unit in ("«", "«а ", "И.", "А-", "-", "_", "а", "A", "1-")),
    *((mask_one, repeated(unit, LENGTH // 2)) for unit in ("паспорт", "датадата")),
    *((mask_one, numbered(pattern)) for pattern in ("ТОО «%» ", "ТОО «А %» ", "Иван %ов, ", "Ли % Ильич, ")),
    (mask_one, f"ТОО {LONGEST_NAME} {repeated('а ', LENGTH // 2)}"),
    (mask_many, numbered("Иван %ов, ")),
    (split_lines, repeated("1.")),
    (split_lines, repeated("а\n")),
    (split_lines, f"{'т' * (LENGTH // 2)}\n{'т' * (LENGTH // 2)}"),
    (split_columns, repeated("Annex 1\n1. А\n")),
    *((remarks_about, repeated(unit)) for unit in ("1.", "1.1, ", "нұсқау")),
    *((mentions, repeated(unit)) for unit in ("1", "1-", "1, 2 және ")),
    (mentions, f"1{' ' * LENGTH}1"),
    *((provisions, repeated(unit)) for unit in ("статья 1 Гражданского кодекса ", "трудов")),
    (provisions, f"Трудовой кодекс{' ' * (LENGTH // 2)}{repeated('ст. 1 ', LENGTH // 2)}"),
    (only_from_the_text, repeated("а")),
    (escaped, repeated("\n")),
    (robots, repeated("a*")),
)


def seconds(case: int) -> float:
    function, text = CASES[case]
    start = time.process_time()
    function(text)
    return time.process_time() - start


type Waiting = Sequence[multiprocessing.pool.AsyncResult[float]]


@pytest.fixture(scope="module")
def measured() -> Iterator[Waiting]:
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        yield [pool.apply_async(seconds, (case,)) for case in range(len(CASES))]


@pytest.mark.parametrize(
    "case", range(len(CASES)), ids=[f"{function.__name__} {text[:14]!r}" for function, text in CASES]
)
def test_a_text_made_to_be_slow_is_read_in_time(measured: Waiting, case: int) -> None:
    assert measured[case].get(timeout=KILLED_AFTER_S) < ENOUGH_S
