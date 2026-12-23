"""Splits a contract into clauses by its printed numbers.

A line can begin with a number without being a clause: "10 working days", "1.500.000 tenge", a point of a list
inside a clause. So a number counts only if it continues the numbering: 4.2 comes after 4.1, 5 comes after 4.
Nothing gets lost: what is no clause of its own stays in the clause before it, and a heading stays with the
clauses under it.

The text comes from outside, so its length may cost time only once: see ``test_hostile_texts.py``.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import zip_longest

from app.documents.process import ReadLine
from app.knowledge.keywords import language_of
from app.schemas.base import Language
from app.schemas.contract import Clause, ParseWarning

_WORD = r"(?:статья|раздел|глава|article|section|§)"
_AFTER = r"(?:-?\s*(?:бап|бөлім|тарау|тармақ)\b\.?)"
_NUMBERED = re.compile(
    rf"^(?P<word>{_WORD}\s*)?(?P<number>\d{{1,3}}(?:\.\d{{1,3}}){{0,7}})(?P<after>{_AFTER})?(?P<dot>\.)?"
    r"(?=\s|$|[^\W\d_]|[«\"(])\s*(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_ANNEX = re.compile(r"^(?:приложение|қосымша|annex|appendix)\b|^№?\s*\d+[-\s]*қосымша\b", re.IGNORECASE)
_ANNEX_LENGTH = 70  # a longer line is a sentence about an annex
_ROMAN = re.compile(r"^[IVXІХ]{1,5}[.\s]\s*[^\W\d_]")  # also typed with Cyrillic letters
_NEW_LINE = re.compile(r"^(?:\d+[.)]|[а-яёәғқңөұүһіa-z]\)|[-–—•*]|\[\*\])\s", re.IGNORECASE)
_ENDS = re.compile(r"[.;:!?]\s*$")
_REFERS = re.compile(
    r"(?:\bп{1,2}\.|\b(?:под)?пункт\w*|\bстать\w*|\bраздел\w*|тармақ\w*|\bбап\w*|\bclauses?|\bsections?"
    r"|\barticles?|\bи|\bили|,)\s*$",
    re.IGNORECASE,
)
_LAST_WORDS = 60  # characters at the end of a line, where such a word would stand
_HEADING_LENGTH = 200
_SKIP = 3  # how many numbers may be missing before we stop to believe in the numbering
_FEWEST = 3
_PARAGRAPH = 60  # shorter paragraphs of a contract without numbers join the next one

type Number = tuple[int, ...]


@dataclass
class _Part:
    """A stretch of the document with its own numbering."""

    name: str | None
    counts: dict[Number, int] = field(default_factory=dict)  # last number below each beginning
    last: Number = ()

    def follows(self, number: Number, certain: bool) -> int | None:
        """How many numbers are missing before this one. ``None``: it does not continue the numbering."""
        if number <= self.last:
            return None
        above, missing = number[:-1], number[-1] - self.counts.get(number[:-1], 0) - 1
        if not 0 <= missing <= (_SKIP if certain else 0):
            return None
        if above and above not in self.counts:  # its section has no number of its own
            before = self.follows(above, certain)
            return None if before is None else before + missing
        return missing

    def take(self, number: Number) -> None:
        for size in range(1, len(number) + 1):
            self.counts[number[: size - 1]] = number[size - 1]
            self.counts.setdefault(number[:size], 0)
        self.last = number


@dataclass
class _Draft:
    part: _Part
    number: Number | None
    printed: str | None
    section: str | None  # a heading without a number of its own
    page: int | None
    start: int
    end: int
    lines: list[ReadLine] = field(default_factory=list)

    @property
    def text(self) -> str:
        return _joined(self.lines)


def _joined(lines: Iterable[ReadLine]) -> str:
    """Lines of a page become sentences. A new paragraph or a point of a list starts a new line."""
    parts: list[str] = []
    before = ""
    for line in lines:
        if not before:
            parts = [line.text]
        elif not line.wraps or _NEW_LINE.match(line.text) or _ENDS.search(before):
            parts += ["\n", line.text]
        elif before.endswith("-") and line.text[:1].islower():
            parts.append(line.text)
        else:
            parts += [" ", line.text]
        before = line.text or before
    return "".join(parts).strip()


@dataclass(frozen=True)
class SplitContract:
    clauses: tuple[Clause, ...]
    languages: tuple[Language, ...]
    warnings: tuple[ParseWarning, ...]


def split(lines: Sequence[ReadLine]) -> SplitContract:
    drafts, warnings = _by_numbers(lines)
    if sum(draft.number is not None for draft in drafts) < _FEWEST:
        drafts, warnings = _by_paragraphs(lines), {ParseWarning.NO_NUMBERS}
    clauses = tuple(_clauses(drafts))
    return SplitContract(clauses, _languages(clauses), tuple(sorted(warnings)))


def _by_numbers(lines: Sequence[ReadLine]) -> tuple[list[_Draft], set[ParseWarning]]:
    parts = {0: _Part(None)}
    drafts: list[_Draft] = []
    warnings: set[ParseWarning] = set()
    section: str | None = None
    start, previous = 0, ReadLine(text="")
    for line in lines:
        end = start + len(line.text)
        annex = bool(_ANNEX.match(line.text)) and len(line.text) <= _ANNEX_LENGTH
        if annex:
            parts, section = {line.column: _Part(line.text.rstrip(" ."))}, None
        part = parts.setdefault(line.column, _Part(None))
        found = None if annex or _goes_on(previous, line) else _numbered(line.text)
        if found is not None and drafts and drafts[-1].part is part:
            heading = _heading_at_the_end(drafts[-1])
            if (
                heading
                and part.last
                and set(found.number) == {1}
                and part.follows(found.number, True) is None
            ):
                part = parts[line.column] = _Part(heading)  # each section counts from one
        else:
            heading = None
        missing = part.follows(found.number, found.certain) if found else None
        rest = line
        if found is not None and missing is not None:
            if missing:
                warnings.add(ParseWarning.NUMBERING_GAP)
            if heading:
                section = heading
                _take_heading_away(drafts[-1])
            part.take(found.number)
            shown = None if section == part.name else section
            drafts.append(_Draft(part, found.number, found.printed, shown, line.page, start, end))
            rest = line.model_copy(update={"text": found.rest})
        elif not drafts or drafts[-1].part is not part:
            drafts.append(_Draft(part, None, None, None, line.page, start, end))
        if rest.text:
            drafts[-1].lines.append(rest)
        drafts[-1].end = end
        start, previous = end + 1, line
    return drafts, warnings


def _goes_on(previous: ReadLine, line: ReadLine) -> bool:
    """The number belongs to a sentence that began on the line above: "according to clause / 4.3 of ..."."""
    same_column = previous.wraps and line.wraps and previous.column == line.column
    return same_column and bool(_REFERS.search(previous.text[-_LAST_WORDS:]))


def _is_heading(text: str) -> bool:
    return (
        len(text) <= 100
        and sum(letter.isalpha() for letter in text) > 3
        and not _ENDS.search(text)
        and (text.isupper() or bool(_ROMAN.match(text)))
    )


def _lines_of_heading(draft: _Draft) -> int:
    """A heading can take two lines. The first line of a clause is its own text, not the next heading."""
    count = 0
    own = 1 if draft.number else 0
    while count < 2 and len(draft.lines) - count > own and _is_heading(draft.lines[-1 - count].text):
        count += 1
    return count


def _heading_at_the_end(draft: _Draft) -> str | None:
    count = _lines_of_heading(draft)
    return " ".join(line.text for line in draft.lines[-count:]) if count else None


def _take_heading_away(draft: _Draft) -> None:
    for line in [draft.lines.pop() for _ in range(_lines_of_heading(draft))]:
        draft.end -= len(line.text) + 1


@dataclass(frozen=True)
class _Found:
    number: Number
    printed: str
    rest: str
    certain: bool  # it looks like the beginning of a clause, so numbers may be missing before it


def _numbered(text: str) -> _Found | None:
    found = _NUMBERED.match(text)
    if found is None:
        return None
    digits = found["number"].split(".")
    if any(item.startswith("0") for item in digits):
        return None  # 0.5 and 1.500.000 are amounts
    rest = found["rest"]
    named = bool(found["word"] or found["after"])
    if len(digits) == 1 and not named and not found["dot"] and not rest[:40].isupper():
        return None  # "10 рабочих дней"
    begins_small = rest[:1].islower()
    return _Found(tuple(map(int, digits)), found["number"], rest, certain=named or not begins_small)


def _by_paragraphs(lines: Sequence[ReadLine]) -> list[_Draft]:
    part, start = _Part(None), 0
    drafts: list[_Draft] = []
    for line in lines:
        end = start + len(line.text)
        if not drafts or not _belongs_to(drafts[-1].lines, line):
            drafts.append(_Draft(part, None, None, None, line.page, start, end))
        drafts[-1].lines.append(line)
        drafts[-1].end = end
        start = end + 1
    return drafts


def _belongs_to(above: Sequence[ReadLine], line: ReadLine) -> bool:
    if (line.wraps and not _ENDS.search(above[-1].text)) or _NEW_LINE.match(line.text):
        return True
    return len(above) < _PARAGRAPH and len(_joined(above)) < _PARAGRAPH


def _clauses(drafts: Sequence[_Draft]) -> Iterable[Clause]:
    """Give IDs, and turn numbers that only introduce others into headings."""
    headings: dict[tuple[int, Number], str] = {}
    names = _names_of_parts(drafts)
    made = 0
    for draft, following in zip_longest(drafts, drafts[1:]):
        text, number, part = draft.text, draft.number or (), id(draft.part)
        if number and following and _introduces(draft, following) and len(text) <= _HEADING_LENGTH:
            headings[part, number] = text
            continue
        if not text:
            continue
        above = [headings.get((part, number[:size])) for size in range(1, len(number))]
        made += 1
        yield Clause(
            clause_id=f"k{made}",
            number=draft.printed,
            part=names[part],
            heading=" / ".join(filter(None, (draft.section, *above))) or None,
            text=text,
            start=draft.start,
            end=draft.end,
            page=draft.page,
        )


def _introduces(draft: _Draft, following: _Draft) -> bool:
    own, next_one = draft.number or (), following.number or ()
    return following.part is draft.part and len(next_one) > len(own) and next_one[: len(own)] == own


_ENOUGH = 5000  # characters, to see the language of a column
_COLUMN = {Language.RU: "русский текст", Language.KZ: "қазақша мәтін", Language.EN: "English text"}


def _names_of_parts(drafts: Sequence[_Draft]) -> dict[int, str | None]:
    """An annex has its title. Two columns that share their numbers are told apart by their language."""
    parts = {id(draft.part): draft.part for draft in drafts}
    names = {key: part.name for key, part in parts.items()}
    columns = {key: "" for key, part in parts.items() if part.name is None and part.last}
    if len(columns) > 1:
        for draft in drafts:
            key = id(draft.part)
            if key in columns and len(columns[key]) < _ENOUGH:
                columns[key] += f"{draft.text} "
        names |= {key: _COLUMN[language_of(text[:_ENOUGH])] for key, text in columns.items()}
    return names


def _languages(clauses: Iterable[Clause]) -> tuple[Language, ...]:
    """Every language with at least a tenth of the text."""
    sizes = dict.fromkeys(Language, 0)
    for clause in clauses:
        sizes[language_of(clause.text)] += len(clause.text)
    return tuple(language for language, size in sizes.items() if size * 10 > sum(sizes.values()))
