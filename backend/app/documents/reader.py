"""Reads the text of a contract. Runs in its own process, see ``process.py``.

The file comes from outside and may be hostile, so this module imports nothing from the rest of the platform:
it gets bytes and returns lines of text. What it finds out about the file itself becomes a warning. It never
leaves something out silently.
"""

import importlib
import io
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from itertools import pairwise
from typing import Any

MAX_PAGES = 200
MAX_CHARS = 600_000
_TINY = 3  # points; nobody can read smaller letters


class Unreadable(Exception):
    """The code of the reason is the only argument."""


@dataclass
class Line:
    text: str
    page: int | None = None
    wraps: bool = False  # it may go on with the sentence of the line above
    column: int = 0  # 1 and 2 are the two languages of one contract, side by side


@dataclass
class Text:
    lines: list[Line]
    warnings: list[str]


def read(kind: str, data: bytes) -> Text:
    lines, warnings = (_read_pdf if kind == "pdf" else _read_docx)(data)
    size = sum(len(line.text) for line in lines)
    if size > MAX_CHARS:
        raise Unreadable("too_long")
    if not size:
        raise Unreadable("no_text")
    return Text(lines, sorted(warnings))


_NUMBER_FIRST = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3})*)[.\s]")


def _same_numbers(left: Iterable[str], right: Iterable[str]) -> bool:
    """Two columns that number their clauses in the same way are one contract in two languages."""
    first, second = (
        {found[1] for text in side if (found := _NUMBER_FIRST.match(text))} for side in (left, right)
    )
    return len(first & second) >= 3 and 2 * len(first & second) >= max(len(first), len(second))


# --- PDF ---------------------------------------------------------------------------------------------


@dataclass
class _Piece:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class _Page:
    number: int
    height: float
    middle: float
    pieces: list[_Piece]


def _read_pdf(data: bytes) -> tuple[list[Line], set[str]]:
    pymupdf: Any = importlib.import_module("pymupdf")  # it has no types
    pymupdf.TOOLS.mupdf_display_errors(False)
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as error:
        raise Unreadable("broken") from error
    if document.needs_pass:
        raise Unreadable("password")
    if document.page_count > MAX_PAGES:
        raise Unreadable("too_long")
    warnings: set[str] = set()
    pages: list[_Page] = []
    for page in document:
        pieces = [
            _Piece("".join(span["text"] for span in line["spans"]), *line["bbox"])
            for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]
            for line in block.get("lines", ())
        ]
        pieces = [piece for piece in pieces if piece.text.strip()]
        if not pieces and page.get_images():
            warnings.add("no_text_layer")
        warnings |= _odd_text(page)
        pages.append(_Page(page.number + 1, page.rect.height, page.rect.width / 2, pieces))
    return _in_reading_order(pages), warnings


def _odd_text(page: Any) -> set[str]:
    """Text that a reader does not see, or that a machine recognised from a picture."""
    covered = any(
        area.width * area.height > 0.5 * page.rect.width * page.rect.height
        for item in page.get_images()
        for area in page.get_image_rects(item[0])
    )
    found = set()
    for span in page.get_texttrace():
        if not any(chr(char[0]).strip() for char in span["chars"]):
            continue
        if span["type"] == 3 and covered:
            found.add("recognised_text")
        elif span["type"] == 3 or span["opacity"] == 0 or span["size"] < _TINY or min(span["color"]) > 0.97:
            found.add("hidden_text")
    return found


def _in_reading_order(pages: list[_Page]) -> list[Line]:
    repeated = _headers_and_footers(pages)
    halves = [(page, _columns(page)) for page in pages if page.pieces]
    if sum(columns is not None for _, columns in halves) * 2 <= len(halves):
        return _lines([(page, row) for page in pages for row in _rows(page.pieces)], repeated)
    sides = [(page, columns or (page.pieces, [])) for page, columns in halves]
    left = [(page, row) for page, columns in sides for row in _rows(columns[0])]
    right = [(page, row) for page, columns in sides for row in _rows(columns[1])]
    if _same_numbers((row.text for _, row in left), (row.text for _, row in right)):
        return _lines(left, repeated, column=1) + _lines(right, repeated, column=2)
    in_turn = [(page, row) for page, columns in sides for side in columns for row in _rows(side)]
    return _lines(in_turn, repeated)


def _columns(page: _Page) -> tuple[list[_Piece], list[_Piece]] | None:
    """The two halves of a page with two columns of text, or nothing."""
    slack = page.middle * 0.04
    right = [piece for piece in page.pieces if piece.x0 >= page.middle - slack]
    left = [piece for piece in page.pieces if piece not in right]
    crossing = [piece for piece in left if piece.x1 > page.middle + slack]
    wide = [piece for piece in right if piece.x1 - piece.x0 > page.middle * 0.4]
    if len(right) < 5 or len(wide) * 2 < len(right) or len(crossing) * 5 > len(left):
        return None
    return left, right


def _rows(pieces: list[_Piece]) -> list[_Piece]:
    """Pieces on one height are one line: a number and its text often come separately."""
    rows: list[list[_Piece]] = []
    for piece in sorted(pieces, key=lambda item: ((item.y0 + item.y1) / 2, item.x0)):
        middle = (piece.y0 + piece.y1) / 2
        if rows and rows[-1][0].y0 < middle < rows[-1][0].y1:
            rows[-1].append(piece)
        else:
            rows.append([piece])
    return [
        _Piece(
            " ".join(item.text.strip() for item in sorted(row, key=lambda item: item.x0)),
            min(item.x0 for item in row),
            min(item.y0 for item in row),
            max(item.x1 for item in row),
            max(item.y1 for item in row),
        )
        for row in rows
    ]


_PAGE_NUMBER = re.compile(
    r"[-–—\s]*(?:(?:стр(?:аница)?|бет|page|p)\.?\s*)?\d{1,3}(?:\s*(?:из|/|of)\s*\d{1,3})?(?:\s*бет)?[-–—\s]*",
    re.I,
)


def _headers_and_footers(pages: list[_Page]) -> set[str]:
    """Lines at the edge of a page that come back on most pages, whatever numbers they contain."""
    seen: Counter[str] = Counter()
    for page in pages:
        edge = {
            _without_digits(row.text)
            for row in _rows(page.pieces)
            if row.y1 < page.height * 0.09 or row.y0 > page.height * 0.91
        }
        seen.update(edge)
    return {text for text, count in seen.items() if count >= 2 and count * 2 > len(pages)}


def _without_digits(text: str) -> str:
    return re.sub(r"\d+", "#", " ".join(text.split()))


def _lines(rows: list[tuple[_Page, _Piece]], repeated: set[str], column: int = 0) -> list[Line]:
    kept = []
    for page, row in rows:
        at_edge = row.y1 < page.height * 0.09 or row.y0 > page.height * 0.91
        if not (at_edge and (_without_digits(row.text) in repeated or _PAGE_NUMBER.fullmatch(row.text))):
            kept.append((page, row))
    steps = [low.y0 - high.y0 for (page, high), (other, low) in pairwise(kept) if page is other]
    usual = sorted(steps)[len(steps) // 4] if steps else 0  # most paragraphs have several lines
    found = []
    for number, (page, row) in enumerate(kept):
        above, high = kept[number - 1] if number else (None, row)
        new_paragraph = above is page and row.y0 - high.y0 > 1.2 * usual
        text = " ".join(row.text.split())
        found.append(Line(text, page.number, wraps=number > 0 and not new_paragraph, column=column))
    return found


# --- DOCX --------------------------------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_OUTSIDE_THE_LINE = {f"{_W}del", f"{_W}moveFrom", f"{_W}pPr", f"{_W}tbl", _FALLBACK}
_CHANGES = (f"{_W}ins", f"{_W}del", f"{_W}moveFrom", f"{_W}moveTo")


def _read_docx(data: bytes) -> tuple[list[Line], set[str]]:
    import docx

    try:
        document = docx.Document(io.BytesIO(data))
        body = document.element.body
    except Exception as error:
        raise Unreadable("broken") from error
    warnings: set[str] = set()
    if any(next(body.iter(tag), None) is not None for tag in _CHANGES):
        warnings.add("tracked_changes")
    if next(body.iter(f"{_W}altChunk"), None) is not None:
        warnings.add("parts_not_read")
    if _hides_text(body):
        warnings.add("hidden_text")
    related = {
        rel.reltype.rsplit("/", 1)[-1]: rel for rel in document.part.rels.values() if not rel.is_external
    }
    notes = _notes(related["footnotes"].target_part.blob) if "footnotes" in related else {}
    styles = document.styles.element
    numbering = _Numbering(
        _parsed(related["numbering"].target_part.blob) if "numbering" in related else None, styles
    )
    return list(_blocks(body, numbering, notes)), warnings


def _parsed(blob: bytes) -> Any:
    from lxml import etree

    return etree.fromstring(blob, etree.XMLParser(resolve_entities=False, no_network=True))


def _notes(blob: bytes) -> dict[str, str]:
    return {
        note.get(f"{_W}id", ""): " ".join(_text(item) for item in note.iter(f"{_W}p")).strip()
        for note in _parsed(blob).iter(f"{_W}footnote")
        if note.get(f"{_W}type") is None
    }


def _is_on(element: Any) -> bool:
    return element is not None and element.get(f"{_W}val", "1") not in ("0", "false", "none", "off")


def _hides_text(body: Any) -> bool:
    for run in body.iter(f"{_W}r"):
        look = run.find(f"{_W}rPr")
        if look is None or not "".join(item.text or "" for item in run.iter(f"{_W}t")).strip():
            continue
        color, size = look.find(f"{_W}color"), look.find(f"{_W}sz")
        white = color is not None and color.get(f"{_W}val", "").upper() == "FFFFFF"
        shaded = look.find(f"{_W}shd") is not None or look.find(f"{_W}highlight") is not None
        tiny = (
            size is not None and size.get(f"{_W}val", "").isdigit() and int(size.get(f"{_W}val")) < 2 * _TINY
        )
        if _is_on(look.find(f"{_W}vanish")) or (white and not shaded) or tiny:
            return True
    return False


def _text(element: Any) -> str:
    """The text of a paragraph with all changes accepted, without the text boxes that hang on it."""
    parts: list[str] = []

    def walk(node: Any) -> None:
        for child in node:
            if child.tag in _OUTSIDE_THE_LINE or child.tag == f"{_W}txbxContent":
                continue
            if child.tag == f"{_W}t":
                parts.append(child.text or "")
            elif child.tag == f"{_W}tab":
                parts.append(" ")
            elif child.tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
            elif child.tag == f"{_W}noBreakHyphen":
                parts.append("-")
            else:
                walk(child)

    walk(element)
    return "".join(parts)


def _blocks(parent: Any, numbering: "_Numbering", notes: dict[str, str]) -> Iterator[Line]:
    for child in parent:
        if child.tag == f"{_W}p":
            yield from _paragraph(child, numbering, notes)
        elif child.tag == f"{_W}tbl":
            yield from _table(child, numbering, notes)
        elif child.tag in (f"{_W}sdt", f"{_W}sdtContent", f"{_W}customXml", f"{_W}ins", f"{_W}moveTo"):
            yield from _blocks(child, numbering, notes)


def _paragraph(element: Any, numbering: "_Numbering", notes: dict[str, str]) -> Iterator[Line]:
    text = _text(element)
    label = numbering.label(element) if text.strip() else ""
    for number, part in enumerate(f"{label} {text}".split("\n")):
        if words := " ".join(part.split()):
            yield Line(words, wraps=number > 0)
    for box in element.iter(f"{_W}txbxContent"):
        if not any(parent.tag == _FALLBACK for parent in box.iterancestors()):
            yield from _blocks(box, numbering, notes)
    for mark in element.iter(f"{_W}footnoteReference"):
        if note := notes.get(mark.get(f"{_W}id", "")):
            yield Line(f"[*] {note}")


def _table(element: Any, numbering: "_Numbering", notes: dict[str, str]) -> Iterator[Line]:
    rows = [
        [list(_blocks(cell, numbering, notes)) for cell in row.iter(f"{_W}tc") if cell.getparent() is row]
        for row in element
        if row.tag == f"{_W}tr"
    ]
    pairs = [row for row in rows if len(row) == 2 and all(row)]
    if len(pairs) * 2 > len(rows) and _same_numbers(
        (line.text for row in pairs for line in row[0]), (line.text for row in pairs for line in row[1])
    ):
        for side in (0, 1):
            for line in (line for row in rows if len(row) > side for line in row[side]):
                line.column = side + 1
                yield line
        return
    for row in rows:
        cells = [" / ".join(line.text for line in cell) for cell in row]
        if any(cells):
            yield Line(" | ".join(cells))


@dataclass
class _Level:
    start: int
    form: str
    text: str
    plain_numbers: bool


class _Numbering:
    """Numbers that Word adds when it shows a document. They are not part of its text."""

    def __init__(self, element: Any, styles: Any) -> None:
        self._levels: dict[str, dict[int, _Level]] = {}
        self._lists: dict[str, tuple[str, dict[int, int]]] = {}  # list -> its pattern and changed starts
        self._counts: dict[str, dict[int, int]] = {}
        self._started: set[str] = set()
        self._styles = {
            style.get(f"{_W}styleId"): (style.find(f"{_W}basedOn"), style.find(f"{_W}pPr/{_W}numPr"))
            for style in styles.iter(f"{_W}style")
        }
        if element is None:
            return
        for pattern in element.iter(f"{_W}abstractNum"):
            self._levels[pattern.get(f"{_W}abstractNumId")] = {
                int(level.get(f"{_W}ilvl")): _Level(
                    int(_value(level, "start", "1")),
                    _value(level, "numFmt", "decimal"),
                    _value(level, "lvlText", ""),
                    _is_on(level.find(f"{_W}isLgl")),
                )
                for level in pattern.iter(f"{_W}lvl")
            }
        for item in element.iter(f"{_W}num"):
            changed = {
                int(change.get(f"{_W}ilvl")): int(_value(change, "startOverride", "1"))
                for change in item.iter(f"{_W}lvlOverride")
                if change.find(f"{_W}startOverride") is not None
            }
            self._lists[item.get(f"{_W}numId")] = (_value(item, "abstractNumId", ""), changed)

    def _place(self, paragraph: Any) -> tuple[str, int] | None:
        """The list and the level of a paragraph, named by itself or by its style."""
        own = paragraph.find(f"{_W}pPr/{_W}numPr")
        name = paragraph.find(f"{_W}pPr/{_W}pStyle")
        level = None if own is None else own.find(f"{_W}ilvl")
        places = [own]
        style = None if name is None else name.get(f"{_W}val")
        for _ in range(10):  # a style can be based on another one
            if style not in self._styles:
                break
            parent, place = self._styles[style]
            places.append(place)
            style = None if parent is None else parent.get(f"{_W}val")
        for place in places:
            if place is not None and (number := place.find(f"{_W}numId")) is not None:
                level = level if level is not None else place.find(f"{_W}ilvl")
                return number.get(f"{_W}val"), 0 if level is None else int(level.get(f"{_W}val"))
        return None

    def label(self, paragraph: Any) -> str:
        place = self._place(paragraph)
        if place is None or place[0] not in self._lists:
            return ""
        name, depth = place
        pattern, changed = self._lists[name]
        levels = self._levels.get(pattern, {})
        if depth not in levels:
            return ""
        counts = self._counts.setdefault(pattern, {})
        if name not in self._started:
            self._started.add(name)
            for level, start in changed.items():
                counts[level] = start - 1
        counts[depth] = counts.get(depth, levels[depth].start - 1) + 1
        for deeper in [level for level in counts if level > depth]:
            del counts[deeper]
        shown = levels[depth]
        if shown.form == "bullet":
            return "–"

        def number(found: re.Match[str]) -> str:
            level = int(found[1]) - 1
            if level not in levels:
                return ""
            form = "decimal" if shown.plain_numbers else levels[level].form
            return _as_number(counts.setdefault(level, levels[level].start), form)

        return re.sub(r"%(\d)", number, shown.text)


def _value(parent: Any, name: str, otherwise: str) -> str:
    element = parent.find(f"{_W}{name}")
    return otherwise if element is None else str(element.get(f"{_W}val", otherwise))


_RUSSIAN = "абвгдежзиклмнопрстуфхцчшщэюя"


def _as_number(value: int, form: str) -> str:
    match form:
        case "lowerLetter" | "upperLetter":
            text = chr(ord("a") + (value - 1) % 26) * ((value - 1) // 26 + 1)
        case "russianLower" | "russianUpper":
            text = _RUSSIAN[(value - 1) % len(_RUSSIAN)] * ((value - 1) // len(_RUSSIAN) + 1)
        case "lowerRoman" | "upperRoman":
            text = _roman(value)
        case "none":
            text = ""
        case "decimalZero":
            text = f"{value:02}"
        case _:
            text = str(value)
    return text.upper() if form.startswith("upper") or form.endswith("Upper") else text


def _roman(value: int) -> str:
    text = ""
    for size, letters in zip(
        (1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1),
        ("m", "cm", "d", "cd", "c", "xc", "l", "xl", "x", "ix", "v", "iv", "i"),
        strict=True,
    ):
        text += letters * (value // size)
        value %= size
    return text


def main() -> None:
    """Bytes in, JSON out. A reason instead of a text is an ordinary answer, not a crash."""
    try:
        text = read(sys.argv[-1], sys.stdin.buffer.read())
        answer: dict[str, object] = asdict(text)
    except Unreadable as error:
        answer = {"reason": error.args[0]}
    sys.stdout.buffer.write(json.dumps(answer, ensure_ascii=False).encode("utf-8", "replace"))
