"""Splits an act into articles and accounts for every number that should be there.

A lost article is a silent error: search would simply never find it. So each gap in the numbers of
chapters, articles and paragraphs needs a note in the text that explains it. Anything unexplained is a
problem, and the importer refuses an act with problems.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise

from app.knowledge.lines import Line, LineKind, read_lines
from app.knowledge.notices import (
    NOT_ABOUT_AN_ARTICLE,
    classify,
    starts_a_remark,
    to_notice,
    without_label,
)
from app.schemas.base import ArticleNumber, Language, NonEmpty, Schema
from app.schemas.legal import Notice

# Raise this with every change of the rules here, in lines.py or in notices.py. The next import then reads
# every edition again. Without it, a corrected rule would never reach the texts that we already have.
READING = 2

_NUMBER = r"\d+(?:-\d+)*"
_ROMAN = r"[IVXІХ]+"  # Latin letters, and the Cyrillic ones that look the same
_KZ_DIVISION = r"кіші бөлім|бөлімше|бөлім|тарау|параграф"

_ARTICLE = {
    Language.RU: re.compile(rf"^Статья\s+({_NUMBER})\s*\.?\s*(.*)$"),
    Language.KZ: re.compile(rf"^({_NUMBER})\s*-?\s*бап\b\s*\.?\s*(.*)$"),
}
# Two headings that ran together, as in "Глава 4. Сделки Статья 147. Понятие сделки".
_SECOND_HEADING = {
    Language.RU: re.compile(rf"(?<=\S)\s+(?=(?:Статья|Параграф)\s+{_NUMBER}\s*\.)"),
    Language.KZ: re.compile(rf"(?<=\S)\s+(?={_NUMBER}\s*-\s*(?:бап|параграф)\s*\.)"),
}
_LEVELS = {
    "раздел": 1,
    "бөлім": 1,
    "подраздел": 2,
    "кіші бөлім": 2,
    "бөлімше": 2,
    "глава": 3,
    "тарау": 3,
    "параграф": 4,
}
_CHAPTER = 3
_PART = re.compile(r"^(?:(?:ОБЩАЯ|ОСОБЕННАЯ) ЧАСТЬ|(?:ЖАЛПЫ|ЕРЕКШЕ) БӨЛ[ІI][КМ])$", re.IGNORECASE)
_DIVISION = re.compile(
    rf"^(?:(?P<name>Раздел|Подраздел|Глава|Параграф)\s+(?P<after>{_NUMBER}|{_ROMAN})"
    rf"|(?P<before>{_NUMBER}|{_ROMAN})\s*-?\s*(?P<kz>{_KZ_DIVISION}))\b",
    re.IGNORECASE,
)
_SUBHEADING = re.compile(rf"^(?:{_ROMAN}|\d+)\.\s+\S")
# Kazakh texts leave the bare number of a removed article: "54-1. Сырттай байқау", "810-812."
_BARE_NUMBER = re.compile(rf"^({_NUMBER})\.")

# Removed by a law, or written from the start to apply only until a date. The end of the word matters:
# "за исключением случаев" is an ordinary part of the law.
_REMOVED = (  # once the source has a slip of the pen: "тапсталды"
    r"(?:исключен[аоы]?\b|(?:алып|алынып)\s+тап?ст|действовал\w*\s+до\s+\d|дейін\s+қолданыста\s+болды)"
)
_ARTICLES_REMOVED = re.compile(
    rf"(?:Стать[а-я]*\s+(?P<ru>{_NUMBER}(?:\s*(?:[-–—,]|и)\s*{_NUMBER})*)"
    rf"|(?P<kz>{_NUMBER}(?:\s*(?:[-–—,]|және)\s*{_NUMBER})*)\s*-?\s*бап\w*)\.?[^.;]{{0,30}}?{_REMOVED}",
    re.IGNORECASE,
)
_DIVISION_REMOVED = re.compile(
    rf"(?:(?:Раздел|Подраздел|Глава|главы|Параграф)\s+(?P<ru>{_NUMBER}|{_ROMAN})"
    rf"|(?P<kz>{_NUMBER}|{_ROMAN})\s*-?\s*(?:{_KZ_DIVISION})\w*)[^.;]{{0,30}}?{_REMOVED}",
    re.IGNORECASE,
)
# An article added and removed later: "Глава 13 дополнена статьей 152-1 ...; исключена Законом ..."
_ADDED_AND_REMOVED = re.compile(
    rf"(?:стать(?:ей|ями)\s+(?P<ru>{_NUMBER})|(?P<kz>{_NUMBER})\s*-\s*бап(?:пен|тармен)).*;\s*{_REMOVED}",
    re.IGNORECASE,
)
_ONE_REMOVED = re.compile(rf"^\W*(?:Сноска\.\s*)?Статья\s+{_REMOVED}", re.IGNORECASE)
_PARAGRAPH = re.compile(r"^(\d+)(?:-\d+)*\s*\.")
# "4. Исключен", "2. - 6. Исключены", "4-8. Алынып тасталды", "2. 01.01.2025 дейін қолданыста болды".
_PARAGRAPHS_REMOVED = re.compile(
    r"^(?P<first>\d+)\s*\.?\s*(?:(?:[-–—,]|и|және)\s*(?P<last>\d+)\s*\.?)?"
    rf"[\s(–—-]*(?:\d{{2}}\.\d{{2}}\.\d{{4}}\s*)?{_REMOVED}",
    re.IGNORECASE,
)
_ABOUT_ARTICLE = re.compile(rf"\bстать[яию]\s+({_NUMBER})|^({_NUMBER})\s*-\s*бап", re.IGNORECASE)


class ParsedArticle(Schema):
    number: ArticleNumber
    title: str
    text: NonEmpty
    anchor: str | None
    headings: tuple[NonEmpty, ...]  # part, section, chapter, from the outside in
    notices: tuple[Notice, ...] = ()
    footnotes: tuple[NonEmpty, ...] = ()  # which laws changed the article, and when that takes effect


class ParsedAct(Schema):
    articles: tuple[ParsedArticle, ...]
    notices: tuple[Notice, ...] = ()  # about the act as a whole
    footnotes: tuple[NonEmpty, ...] = ()  # those before the first article: changes in the whole text
    explained: Mapping[str, str] = {}  # what is missing on purpose, with the note that says so
    problems: tuple[NonEmpty, ...] = ()


@dataclass
class _Heading:
    level: int
    number: str
    title: str


@dataclass
class _Article:
    number: str
    title: str
    anchor: str | None
    headings: tuple[_Heading, ...]
    start: int
    text: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    footnotes: list[str] = field(default_factory=list)


@dataclass
class _Reader:
    language: Language
    articles: list[_Article] = field(default_factory=list)
    divisions: list[tuple[int, _Heading]] = field(default_factory=list)  # with their position
    path: list[_Heading] = field(default_factory=list)
    remarks: list[tuple[_Article | None, str]] = field(default_factory=list)
    notes: list[tuple[int, str]] = field(default_factory=list)  # may explain a gap
    unknown: list[tuple[int, str]] = field(default_factory=list)  # headings that fit no pattern
    title_is_open: _Article | _Heading | None = None  # a title can go on in the next line
    remark_is_open: bool = False

    def read(self, lines: Sequence[Line]) -> None:
        for position, line in enumerate(lines):
            remark = without_label(line.text) if line.kind is not LineKind.TEXT else None
            if line.kind is LineKind.REMARK or remark is not None:
                self._remark(line.text if remark is None else remark, labelled=remark is not None)
                continue
            self.remark_is_open = False
            if line.kind is LineKind.HEADING:
                for text in _SECOND_HEADING[self.language].split(line.text):
                    self._heading(position, text, line.anchor)
            elif line.kind is LineKind.HISTORY:
                self.notes.append((position, line.text))
            else:
                self._text(position, line)

    def _heading(self, position: int, text: str, anchor: str | None) -> None:
        if found := _ARTICLE[self.language].match(text):
            article = _Article(found[1], found[2], anchor, tuple(self.path), position)
            self.articles.append(article)
            self.title_is_open = article
        elif heading := _division(text):
            self.path = [outer for outer in self.path if outer.level < heading.level]
            self.path.append(heading)
            self.divisions.append((position, heading))
            self.title_is_open = heading
        elif self.title_is_open is not None:
            self.title_is_open.title = f"{self.title_is_open.title} {text}".strip()
        elif self.articles:  # before the first article there can be a link to the contents
            self.unknown.append((position, text))

    def _text(self, position: int, line: Line) -> None:
        self.title_is_open = None
        if not self.articles:
            return  # the preamble belongs to no article
        article = self.articles[-1]
        # In old texts such a note looks like the law: "(Статья 2 исключена - Законом РК от ...)".
        if _ARTICLES_REMOVED.match(line.text.lstrip("( ")) and article.number not in _removed_articles(
            line.text
        ):
            self.notes.append((position, line.text))
            return
        article.text.append(line.text)
        article.anchor = article.anchor or line.anchor

    def _remark(self, text: str, labelled: bool) -> None:
        self.title_is_open = None
        if self.remark_is_open and not labelled and not starts_a_remark(text):
            article, before = self.remarks[-1]
            self.remarks[-1] = (article, f"{before} {text}".strip())
        else:
            self.remarks.append((self.articles[-1] if self.articles else None, text))
        self.remark_is_open = True


def parse_act(source: str, language: Language) -> ParsedAct:
    reader = _Reader(language)
    reader.read(read_lines(source))
    if not reader.articles:
        return ParsedAct(articles=(), problems=("no article was found",))
    about_the_act = _attach(reader)
    first = reader.articles[0].start
    explained: dict[str, str] = {}
    problems = [*_check_headings(reader), *_check_order(reader.articles)]
    kept = _without_removed(reader, explained, problems)
    problems += _check_articles(kept, reader.notes, explained)
    problems += [problem for article in kept for problem in _check_paragraphs(article)]
    problems += _check_chapters(reader.divisions, reader.notes, explained)
    return ParsedAct(
        articles=tuple(_finish(article) for article in kept),
        notices=tuple(map(to_notice, about_the_act)),
        footnotes=tuple(text for position, text in reader.notes if position < first),
        explained=explained,
        problems=tuple(problems),
    )


def _division(text: str) -> _Heading | None:
    if _PART.match(text):
        return _Heading(0, "", text)
    if found := _DIVISION.match(_kazakh_letters(text)):
        level = _LEVELS[(found["name"] or found["kz"]).lower()]
        return _Heading(level, found["after"] or found["before"], text)
    if _SUBHEADING.match(text):
        return _Heading(5, "", text)
    return None


def _kazakh_letters(text: str) -> str:
    """Old texts use the Latin letter i in Kazakh words."""
    return text.replace("i", "і").replace("I", "І")


def _attach(reader: _Reader) -> list[str]:
    """Give each remark to its article. Returns those about the act as a whole.

    "Статья 22 вводится в действие после ..." stands before the heading of article 22, so a number in
    the remark says more than its place.
    """
    by_number = {article.number: article for article in reader.articles}
    about_the_act: list[str] = []
    for place, text in reader.remarks:
        if not text:
            continue
        if place is None or classify(text) in NOT_ABOUT_AN_ARTICLE:
            about_the_act.append(text)
            continue
        # After "см." comes the place of a rule, not the article that the remark is about.
        found = _ABOUT_ARTICLE.search(re.split(r"\bсм\.", text)[0])
        named = by_number.get(found[1] or found[2]) if found else None
        (named or place).notices.append(text)
    return about_the_act


def _without_removed(reader: _Reader, explained: dict[str, str], problems: list[str]) -> list[_Article]:
    """Drop articles whose heading is still there although the text was removed."""
    kept = []
    ends = [article.start for article in reader.articles[1:]] + [10**9]
    for article, end in zip(reader.articles, ends, strict=True):
        article.footnotes = [text for position, text in reader.notes if article.start <= position < end]
        if article.text:
            kept.append(article)
            continue
        removed = (note for note in article.footnotes if re.search(_REMOVED, note, re.IGNORECASE))
        reason = next(removed, None)
        if reason is None and re.search(_REMOVED, article.title, re.IGNORECASE):
            reason = article.title
        if reason:
            explained[article.number] = reason
        else:
            problems.append(f"article {article.number} has no text")
    return kept


def _check_headings(reader: _Reader) -> list[str]:
    problems = []
    for position, text in reader.unknown:
        bare = _BARE_NUMBER.match(text)
        note = next((note for place, note in reader.notes if place > position), "")
        if not bare or _spelled_out(bare[1])[0] not in _removed_articles(note):
            problems.append(f"unknown heading: {text[:80]}")
    return problems


def _check_order(articles: Iterable[_Article]) -> list[str]:
    return [
        f"article {after.number} comes after {before.number}"
        for before, after in pairwise(articles)
        if sort_key(after.number) <= sort_key(before.number)
    ]


def _check_articles(
    articles: Sequence[_Article], notes: Sequence[tuple[int, str]], explained: dict[str, str]
) -> list[str]:
    problems = []
    first = sort_key(articles[0].number)[0] if articles else 1
    if first != 1 and not _continues_another_act(first):
        problems.append(f"the first article is {first}")
    for before, after in pairwise(articles):
        between = [text for position, text in notes if before.start < position < after.start]
        for number, text in _removals(between):
            explained.setdefault(number, text)
        missing = range(sort_key(before.number)[0] + 1, sort_key(after.number)[0])
        left = [str(number) for number in missing if str(number) not in explained]
        whole = next((text for text in between if _DIVISION_REMOVED.search(text)), None)
        unnamed = [text for text in between if _ONE_REMOVED.match(text)]
        for number in list(left):
            reason = whole or (unnamed.pop(0) if unnamed else None)
            if reason:
                explained[number] = reason
                left.remove(number)
        problems += [f"article {number} is missing and no note explains it" for number in left]
    return problems


def _check_paragraphs(article: _Article) -> list[str]:
    """Not every paragraph has a number, so this sees less than the check of articles."""
    numbers = {int(found[1]) for line in article.text if (found := _PARAGRAPH.match(line))}
    removed: set[int] = set()
    for note in (*article.text, *article.footnotes, *article.notices):
        if found := _PARAGRAPHS_REMOVED.match(note):
            removed.update(range(int(found["first"]), int(found["last"] or found["first"]) + 1))
    missing = set(range(1, max(numbers, default=0))) - numbers - removed
    return [
        f"paragraph {number} of article {article.number} is missing and no note explains it"
        for number in sorted(missing)
    ]


def _continues_another_act(first: int) -> bool:
    """The Special Part of the Civil Code goes on where the General Part ends."""
    return first > 100


def _check_chapters(
    divisions: Sequence[tuple[int, _Heading]], notes: Sequence[tuple[int, str]], explained: dict[str, str]
) -> list[str]:
    problems = []
    chapters = [(position, heading) for position, heading in divisions if heading.level == _CHAPTER]
    for (start, before), (end, after) in pairwise(chapters):
        first, last = _value(before.number), _value(after.number)
        printed_twice = before.title == after.title
        if last < first or (last == first and "-" not in after.number and not printed_twice):
            problems.append(f"chapter {after.number} comes after chapter {before.number}")
        between = [text for position, text in notes if start < position < end]
        for number in range(first + 1, last):
            reason = next((text for text in between if number in _removed_divisions(text)), None)
            if reason:
                explained[f"chapter {number}"] = reason
            else:
                problems.append(f"chapter {number} is missing and no note explains it")
    return problems


def _removals(notes: Iterable[str]) -> list[tuple[str, str]]:
    return [(number, text) for text in notes for number in _removed_articles(text)]


def _removed_articles(text: str) -> list[str]:
    numbers: list[str] = []
    for found in _ARTICLES_REMOVED.finditer(text):
        for piece in re.split(r"\s*(?:,|и|және)\s*", found["ru"] or found["kz"]):
            numbers += _spelled_out(piece)
    if again := _ADDED_AND_REMOVED.search(text):
        numbers.append(again["ru"] or again["kz"])
    return numbers


def _spelled_out(piece: str) -> list[str]:
    """ "810-812" is a range of three articles, "54-1" is one inserted article."""
    limits = re.split(r"\s*[-–—]\s*", piece)
    if len(limits) == 2 and int(limits[0]) < int(limits[1]):
        return [str(number) for number in range(int(limits[0]), int(limits[1]) + 1)]
    return [piece]


def _removed_divisions(text: str) -> list[int]:
    return [_value(found["ru"] or found["kz"]) for found in _DIVISION_REMOVED.finditer(_kazakh_letters(text))]


def sort_key(number: str) -> tuple[int, ...]:
    return tuple(map(int, number.split("-")))


def _value(number: str) -> int:
    if number[0].isdigit():
        return int(number.split("-")[0])
    digits = [{"I": 1, "V": 5, "X": 10}[letter] for letter in _latin(number)]
    return sum(-a if a < b else a for a, b in pairwise([*digits, 0]))


def _latin(roman: str) -> str:
    return roman.upper().replace("І", "I").replace("Х", "X")


def _finish(article: _Article) -> ParsedArticle:
    return ParsedArticle(
        number=article.number,
        title=article.title,
        text="\n".join(article.text),
        anchor=article.anchor,
        headings=tuple(heading.title for heading in article.headings),
        notices=tuple(map(to_notice, article.notices)),
        footnotes=tuple(article.footnotes),
    )
