"""Invented contracts, and the Word and PDF files that are made from them for the measurements.

``datasets/contracts/README.md`` explains the marks in the texts.
"""

import importlib
import io
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from app.documents.files import FileKind
from app.documents.masking import Kind
from app.schemas.contract import ParseWarning

pymupdf: Any = importlib.import_module("pymupdf")  # it has no types

_MARK = re.compile(r"\[(?P<kind>#|part)?\s?(?P<number>[\d.]*)\]\s*(?P<text>.*)")
_PERSONAL = re.compile(r"\{\{(\w+):(.*?)\}\}")


@dataclass(frozen=True)
class Personal:
    start: int
    end: int
    kind: Kind


@dataclass(frozen=True)
class Paragraph:
    """One paragraph of a contract. ``starts`` says whether a clause begins with it."""

    text: str
    starts: bool
    number: str | None = None
    printed: str | None = None  # the number as it looks in the document
    heading: bool = False
    annex: bool = False
    personal: tuple[Personal, ...] = ()

    @property
    def whole(self) -> str:
        return f"{self.printed} {self.text}" if self.printed else self.text


@dataclass(frozen=True)
class Sample:
    name: str
    signed: date
    looks: tuple[str, ...]  # of the numbers, by depth
    warnings: frozenset[ParseWarning]
    columns: tuple[tuple[Paragraph, ...], ...]  # two languages side by side, or only one

    @property
    def clauses(self) -> list[tuple[str | None, str]]:
        """The right result: the number and the text of every clause."""
        found: list[tuple[str | None, list[str]]] = []
        for column in self.columns:
            for item in column:
                if item.heading:
                    continue
                if item.starts:
                    found.append((item.number, []))
                found[-1][1].append(item.text)
        return [(number, " ".join(" ".join(lines).split())) for number, lines in found]


def load_samples(folder: Path) -> list[Sample]:
    return [_sample(yaml.safe_load(path.read_text("utf-8"))) for path in sorted(folder.glob("*.yaml"))]


def _sample(data: Mapping[str, Any]) -> Sample:
    looks = tuple(data["print"])
    return Sample(
        name=data["id"],
        signed=data["signed"],
        looks=looks,
        warnings=frozenset(map(ParseWarning, data["warnings"])),
        columns=tuple(
            tuple(
                _paragraph(line, looks, first=number == 0) for number, line in enumerate(block.splitlines())
            )
            for block in data["text"]
        ),
    )


def load_sentences(path: Path) -> list[Paragraph]:
    marked = [_without_marks(line) for line in yaml.safe_load(path.read_text("utf-8"))]
    return [Paragraph(text, starts=True, personal=personal) for text, personal in marked]


def _without_marks(marked: str) -> tuple[str, tuple[Personal, ...]]:
    text, personal, position = "", [], 0
    for item in _PERSONAL.finditer(marked):
        text += marked[position : item.start()]
        personal.append(Personal(len(text), len(text) + len(item[2]), Kind(item[1])))
        text += item[2]
        position = item.end()
    return text + marked[position:], tuple(personal)


def _paragraph(line: str, looks: Sequence[str], first: bool) -> Paragraph:
    mark = _MARK.fullmatch(line)
    text, personal = _without_marks(mark["text"] if mark else line)
    if mark is None:
        return Paragraph(text, starts=first, personal=personal)
    number = mark["number"] or None
    return Paragraph(
        text,
        starts=mark["kind"] != "#",
        number=number,
        printed=looks[number.count(".")].format(number) if number else None,
        heading=mark["kind"] == "#",
        annex=mark["kind"] == "part",
        personal=personal,
    )


# --- Files -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Layout:
    name: str
    kind: FileKind
    make: Callable[[Sample], bytes]
    fits: Callable[[Sample], bool]


def _word(sample: Sample) -> bytes:
    import docx

    document = docx.Document()
    for item in sample.columns[0]:
        document.add_paragraph(item.whole)
    return _saved(document)


def _word_table(sample: Sample) -> bytes:
    """Each clause is a row, with one language in each column."""
    import docx

    document = docx.Document()
    rows = [_rows(column) for column in sample.columns]
    table = document.add_table(rows=0, cols=2)
    for pair in zip(*rows, strict=True):
        for cell, texts in zip(table.add_row().cells, pair, strict=True):
            cell.text = texts[0]
            for text in texts[1:]:
                cell.add_paragraph(text)
    return _saved(document)


def _rows(column: Sequence[Paragraph]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in column:
        if item.starts or item.heading:
            rows.append([])
        rows[-1].append(item.whole)
    return rows


def _word_with_its_own_numbers(sample: Sample) -> bytes:
    """Word writes the numbers. In the file there is only the place of each paragraph in a list."""
    import docx
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    document = docx.Document()
    numbering = document.part.numbering_part.element
    depths = range(max(len(sample.looks), 1))
    levels = "".join(
        f'<w:lvl w:ilvl="{depth}"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="'
        + sample.looks[depth].format(".".join(f"%{item + 1}" for item in range(depth + 1)))
        + '"/></w:lvl>'
        for depth in depths
    )
    pattern = parse_xml(f'<w:abstractNum {nsdecls("w")} w:abstractNumId="77">{levels}</w:abstractNum>')
    numbering.insert(0, pattern)
    lists = 0

    def new_list() -> int:
        nonlocal lists
        lists += 1
        again = "".join(
            f'<w:lvlOverride w:ilvl="{depth}"><w:startOverride w:val="1"/></w:lvlOverride>'
            for depth in depths
        )
        numbering.append(
            parse_xml(
                f'<w:num {nsdecls("w")} w:numId="{770 + lists}"><w:abstractNumId w:val="77"/>{again}</w:num>'
            )
        )
        return 770 + lists

    current = new_list()
    for item in sample.columns[0]:
        if (
            item.number == "1"
            and not item.heading
            and document.paragraphs
            and lists
            and _used(document, current)
        ):
            current = new_list()
        paragraph = document.add_paragraph(item.text)
        if item.number:
            place = (
                f'<w:numPr {nsdecls("w")}><w:ilvl w:val="{item.number.count(".")}"/>'
                f'<w:numId w:val="{current}"/></w:numPr>'
            )
            paragraph._p.get_or_add_pPr().append(parse_xml(place))
    return _saved(document)


def _used(document: Any, number: int) -> bool:
    return f'w:numId w:val="{number}"' in document.element.xml


def _saved(document: Any) -> bytes:
    target = io.BytesIO()
    document.save(target)
    return target.getvalue()


_PAGE_WIDTH, _PAGE_HEIGHT = 595.0, 842.0


def _pdf(sample: Sample) -> bytes:
    pages = _Pages(header=f"Договор {sample.signed:%d.%m.%Y}")
    for item in sample.columns[0]:
        pages.write(item.whole, 60, _PAGE_WIDTH - 60)
    return pages.saved()


def _pdf_columns(sample: Sample) -> bytes:
    pages = _Pages(header=f"{sample.signed:%d.%m.%Y}")
    middle = _PAGE_WIDTH / 2
    for pair in zip(*(_rows(column) for column in sample.columns), strict=True):
        pages.write_side_by_side(pair, ((45, middle - 10), (middle + 10, _PAGE_WIDTH - 45)))
    return pages.saved()


class _Pages:
    """Sets text line by line, with a header and page numbers, like a word processor."""

    def __init__(self, header: str) -> None:
        self._font = pymupdf.Font("helv")  # it has the Kazakh letters
        self._header = header
        self._document = pymupdf.open()
        self._size = 10.5
        self._new_page()

    def _new_page(self) -> None:
        self._page = self._document.new_page(width=_PAGE_WIDTH, height=_PAGE_HEIGHT)
        self._y = 80.0
        self._put(60, 40, self._header)
        self._put(_PAGE_WIDTH / 2, _PAGE_HEIGHT - 30, str(self._document.page_count))

    def _put(self, x: float, y: float, text: str) -> None:
        writer = pymupdf.TextWriter(self._page.rect)
        writer.append((x, y), text, font=self._font, fontsize=self._size)
        writer.write_text(self._page)

    def _wrapped(self, text: str, width: float) -> list[str]:
        lines = [""]
        for word in text.split():
            longer = f"{lines[-1]} {word}".strip()
            if lines[-1] and self._font.text_length(longer, self._size) > width:
                lines.append(word)
            else:
                lines[-1] = longer
        return lines

    def write(self, text: str, left: float, right: float) -> None:
        self.write_side_by_side(([text],), ((left, right),))

    def write_side_by_side(
        self, columns: Sequence[Sequence[str]], places: Sequence[tuple[float, float]]
    ) -> None:
        lines = [
            [line for text in texts for line in self._wrapped(text, right - left)]
            for texts, (left, right) in zip(columns, places, strict=True)
        ]
        for number in range(max(map(len, lines))):
            if self._y > _PAGE_HEIGHT - 70:
                self._new_page()
            for column, (left, _) in zip(lines, places, strict=True):
                if number < len(column):
                    self._put(left, self._y, column[number])
            self._y += 14
        self._y += 4

    def saved(self) -> bytes:
        return bytes(self._document.tobytes())


def _alone(sample: Sample) -> bool:
    return len(sample.columns) == 1


def _alone_and_without_gaps(sample: Sample) -> bool:
    return _alone(sample) and ParseWarning.NUMBERING_GAP not in sample.warnings  # Word leaves out no number


LAYOUTS = (
    Layout("Word, typed numbers", "docx", _word, _alone),
    Layout("Word, automatic numbers", "docx", _word_with_its_own_numbers, _alone_and_without_gaps),
    Layout("Word, two languages in a table", "docx", _word_table, lambda sample: not _alone(sample)),
    Layout("PDF with page headers", "pdf", _pdf, _alone),
    Layout("PDF, two languages in columns", "pdf", _pdf_columns, lambda sample: not _alone(sample)),
)
