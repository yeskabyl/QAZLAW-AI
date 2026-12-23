"""Provisions that a text names, such as "статья 131 Трудового кодекса" or "Еңбек кодексінің 131-бабы".

A named article is looked up exactly. Search by meaning would only guess it.

These rules also read contracts, and those can be written to be slow: see ``test_hostile_texts.py``.
"""

import re
from bisect import bisect_left
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import NamedTuple

from app.schemas.report import mentions

# How people write the names of our acts: full names in three languages and the usual abbreviations.
_NAMES: Mapping[str, str] = MappingProxyType(
    {
        # Not "конституционный закон": such laws are acts of their own.
        "K2600000000": r"конституци(?:я(?!лық)\w{0,12}|и|ю|ей)\b|\bconstitution\b",
        "K940001000_": r"гражданск\w{1,4} кодекс|\bГК\b|азаматтық кодекс|\bcivil code",
        "K990000409_": r"гражданск\w{1,4} кодекс|\bГК\b|азаматтық кодекс|\bcivil code",
        "K1500000414": r"трудов\w{1,4} кодекс|\bТК\b|еңбек кодекс|labou?r code",
        "K1500000375": r"предпринимательск\w{1,4} кодекс|\bПК\b|кәсіпкерлік кодекс|entrepreneurial code",
        # A hyphen before the word means the code of criminal or administrative procedure.
        "K1500000377": r"(?<!-)процессуальн\w{1,4} кодекс|\bГПК\b|(?<!-)процестік кодекс"
        r"|civil procedur\w{1,4} code|code of civil procedure",
        "Z100000274_": r"защите прав потребител|тұтынушылардың құқықтарын|consumer protection",
        "Z970000094_": r"жилищных отношениях|тұрғын үй қатынастары|housing relations",
        "Z980000220_": r"товариществах с ограниченной|жауапкершілігі шектеулі|limited liability partnership",
        "Z970000151_": r"\bо языках|тіл(?:дер)? туралы|law on languages",
        "Z1300000094": r"персональных данных|дербес деректер|personal data",
        "Z2500000230": r"искусственном интеллекте|жасанды интеллект|artificial intelligence",
        "Z1600000480": r"о правовых актах|құқықтық актілер туралы|law on legal acts",
    }
)
_PATTERNS = {act_id: re.compile(names, re.IGNORECASE) for act_id, names in _NAMES.items()}

# What may stand between a number and the name of its act: the end of a word, and words such as "Закона
# Республики Казахстан от 4 мая 2010 года № 274-IV". Any other word may belong to a different act.
_DIRECTLY = re.compile(
    r"\w{0,8}(?:[\s«»\"“”'(),.№-]|\b(?:\d+|[IVX]+|закон\w*|республик\w*|казахстан\w*|рк|от|об?|года?|г"
    r"|заң\w*|қазақстан\w*|республикасы\w*|қр|жылғы|қорғау|туралы|of|the|law|on|republic|kazakhstan"
    r"|январ\w*|феврал\w*|март\w*|апрел\w*|ма[яй]|ию[нл]\w*|август\w*|(?:сент|окт|но|дек)\w*бр\w*)\b)*",
    re.IGNORECASE,
)


_FARTHEST = 200  # characters between the two, if they belong together
_NEIGHBOURS = 4  # names of acts on each side of a number; two acts can share one place


class _Name(NamedTuple):
    start: int
    end: int
    act_id: str


class Named(NamedTuple):
    acts: tuple[str, ...]  # two acts can share a name, as the two parts of the Civil Code do
    article: str
    certain: bool  # the name stands directly at the number, so the text cannot mean another act


def provisions(text: str) -> tuple[Named, ...]:
    """The articles that a text names, in its order. Each goes with the nearest name of an act."""
    names = sorted(
        _Name(*found.span(), act_id) for act_id, name in _PATTERNS.items() for found in name.finditer(text)
    )
    found: dict[Named, None] = {}
    for start, end, numbers in mentions(text) if names else ():
        nearest = _nearest(names, start, end)
        between = {(end, name.start) if name.start >= end else (name.end, start) for name in nearest}
        certain = all(
            last - first <= _FARTHEST and _DIRECTLY.fullmatch(text[first:last]) for first, last in between
        )
        acts = tuple(dict.fromkeys(name.act_id for name in nearest))
        found |= dict.fromkeys(Named(acts, number, certain) for number in numbers)
    return tuple(found)


def _nearest(names: Sequence[_Name], start: int, end: int) -> list[_Name]:
    """The names closest to a number, on either side. ``names`` stand in the order of the text."""
    after = bisect_left(names, start, key=lambda name: name.start)
    around = names[max(after - _NEIGHBOURS, 0) : after + _NEIGHBOURS]
    distances = [max(name.start - end, start - name.end, 0) for name in around]
    return [name for name, distance in zip(around, distances, strict=True) if distance == min(distances)]


def named_provisions(text: str) -> tuple[tuple[str, str], ...]:
    """Pairs of act and article to look up. A wrong guess does no harm here: the search follows anyway."""
    return tuple(dict.fromkeys((act_id, item.article) for item in provisions(text) for act_id in item.acts))
