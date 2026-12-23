"""Turns the HTML of an act into plain lines of four kinds.

The markup of adilet.zan.kz has grown over thirty years. What stays the same is what a reader sees:
headings are bold, the history of changes is grey, remarks of the publisher are red, and everything
else is the law itself. So each line is judged by how all of its text looks, not by the tag around it.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum

from lxml import etree, html

_BLOCKS = frozenset({"p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "tr", "div", "li", "article"})
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_RED = re.compile(r"^#?ff0000$", re.IGNORECASE)
_ANCHOR = re.compile(r"^z\d+$")
_SIGNATURE = re.compile(r"^(Президент|Қазақстан Республикасының\s+Президент|Премьер-Министр)")
_SHORTEST_REMARK = 10  # in Kazakh texts a paragraph number alone can be red: "4.", "2)"
_FOOTNOTE = re.compile(r"^(?:Сноска|Ескерту)\s*\.")  # some are printed like the law


class LineKind(StrEnum):
    HEADING = "heading"
    TEXT = "text"
    HISTORY = "history"  # which laws changed the text, and when
    REMARK = "remark"  # the publisher tells the reader something about the text


@dataclass(frozen=True)
class Line:
    kind: LineKind
    text: str
    anchor: str | None  # where a link can point to
    block: int  # lines of one block belong together, as in a title that goes over two lines


@dataclass
class _Look:
    """How a piece of text looks, inherited from the elements around it."""

    bold: bool = False
    grey: bool = False
    red: bool = False
    link: bool = False


@dataclass
class _Reader:
    lines: list[Line] = field(default_factory=list)
    pieces: list[tuple[str, _Look]] = field(default_factory=list)
    anchor: str | None = None
    block: int = 0

    def read(self, element: etree._Element, look: _Look) -> None:
        tag = element.tag
        if not isinstance(tag, str) or tag in ("svg", "script", "style"):  # comments have no string tag
            return
        look = _Look(
            bold=look.bold or tag == "b" or tag in _HEADINGS,
            grey=look.grey or "note" in (element.get("class") or "").split(),
            red=look.red or (tag == "font" and bool(_RED.match(element.get("color") or ""))),
            link=look.link or tag == "a",
        )
        is_block = tag in _BLOCKS
        if is_block or tag == "br":
            self.end_line()
        if is_block:
            self.block += 1
        if tag == "table" and _is_signature(element):
            return
        for name in (element.get("id"), element.get("name")):
            if name and _ANCHOR.match(name):
                self.anchor = name
        if tag in ("td", "th") and any(_plain(piece) for piece, _ in self.pieces):
            self.pieces.append((" | ", look))
        self.pieces.append((element.text or "", look))
        for child in element:
            self.read(child, look)
            self.pieces.append((child.tail or "", look))
        if is_block:
            self.end_line()
            self.block += 1

    def end_line(self) -> None:
        text = _plain("".join(piece for piece, _ in self.pieces))
        if text:
            self.lines.append(Line(self._kind(text), text, self.anchor, self.block))
            self.anchor = None
        self.pieces = []

    def _kind(self, text: str) -> LineKind:
        looks = [look for piece, look in self.pieces if _plain(piece)]
        first = looks[0]
        # Links inside grey and red lines are often outside the coloured element.
        if (first.grey and all(look.grey or look.link for look in looks)) or _FOOTNOTE.match(text):
            return LineKind.HISTORY
        if first.red and all(look.red or look.link for look in looks) and len(text) >= _SHORTEST_REMARK:
            return LineKind.REMARK
        if all(look.bold for look in looks):
            return LineKind.HEADING
        return LineKind.TEXT


def read_lines(source: str) -> tuple[Line, ...]:
    root = html.document_fromstring(source)
    reader = _Reader()
    for article in root.iter("article"):
        reader.read(article, _Look())
        reader.end_line()
        return tuple(reader.lines)
    raise ValueError("the page has no <article> element")


def _is_signature(table: etree._Element) -> bool:
    text = _plain(" ".join(_texts(table)))
    return bool(_SIGNATURE.match(text)) and len(text) < 200


def _texts(element: etree._Element) -> Iterator[str]:
    for text in element.itertext():
        yield str(text)


def _plain(text: str) -> str:
    return re.sub(r"[\s\u00a0\u200b\ufeff]+", " ", text).strip()
