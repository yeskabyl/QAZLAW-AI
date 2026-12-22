"""Cuts long articles into passages for search.

A vector describes one idea well and ten ideas badly. So a long article becomes several passages, cut
where the legislator cut it: at numbered paragraphs, and only if one of them is too long, at its parts.
"""

import re
from collections.abc import Iterable

LONGEST_PASSAGE = 2_000  # characters, with the title

_PARAGRAPH = re.compile(r"^\d+(?:-\d+)*\.\s")
_SENTENCE = re.compile(r"(?<=[.;:!?])\s+")


def split_article(title: str, text: str) -> tuple[str, ...]:
    """The passages of an article, without the title. Together they hold the whole text, in order."""
    room = max(LONGEST_PASSAGE - len(title) - 1, LONGEST_PASSAGE // 2)
    if len(text) <= room:
        return (text,)
    pieces: list[str] = []
    for paragraph in _paragraphs(text):
        if len(paragraph) <= room:
            pieces.append(paragraph)
        else:
            pieces += _pack(paragraph.split("\n"), "\n", room)
    return tuple(_pack(pieces, "\n", room))


def to_embed(title: str, passage: str) -> str:
    """What the model reads. With the title, a passage from the middle still says what it is about."""
    return f"{title}\n{passage}" if title else passage


def _paragraphs(text: str) -> list[str]:
    found: list[list[str]] = [[]]
    for line in text.split("\n"):
        if _PARAGRAPH.match(line) and found[-1]:
            found.append([])
        found[-1].append(line)
    return ["\n".join(lines) for lines in found]


def _pack(parts: Iterable[str], separator: str, room: int) -> list[str]:
    """Join neighbours as long as they fit. A part that is too long alone is cut at sentences or words."""
    packed: list[str] = []
    for part in parts:
        if len(part) > room:
            by_word = separator == " "
            words = part.split(" ") if by_word else _SENTENCE.split(part)
            packed += [part] if by_word and len(words) == 1 else _pack(words, " ", room)
        elif packed and len(packed[-1]) + len(separator) + len(part) <= room:
            packed[-1] = f"{packed[-1]}{separator}{part}"
        else:
            packed.append(part)
    return packed
