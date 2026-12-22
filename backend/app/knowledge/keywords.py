"""Search by words, as an addition to search by meaning.

PostgreSQL knows no Kazakh word forms. So words are compared by their groups of three letters, which works
the same way for Russian and Kazakh endings. A whole word that is the same counts in addition. The ranking
formula is BM25.
"""

import re
from array import array
from collections import Counter
from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray

from app.schemas.base import Language

_WORD = re.compile(r"\w+")
_KAZAKH = re.compile(r"[әғқңөұүһі]")
_CYRILLIC = re.compile(r"[а-яёәғқңөұүһі]")
# Small words that only one of the two languages has. Some Kazakh sentences contain no Kazakh letter.
_KAZAKH_WORD = re.compile(
    r"ма|ме|ба|бе|па|пе|мен|бен|пен|бар|егер|емес|осы|неше|бола|болады|болса|ала|алады|бере|береді|керек"
    r"|бойынша|туралы"
)
_RUSSIAN_WORD = re.compile(
    r"и|в|во|на|с|со|по|за|из|от|до|для|при|о|об|к|что|как|ли|или|если|кто|когда|где|я|мне|меня|это|какой"
    r"|какая|какие|сколько|можно|нужно"
)
_SATURATION, _LENGTH = 1.5, 0.75  # the usual constants of BM25
_LATIN_I = str.maketrans("i", "і")  # old Kazakh texts are typed with the Latin letter


def language_of(query: str) -> Language:
    """Kazakh, Russian or English, judged by letters and small words."""
    words = _WORD.findall(query.lower())
    if 2 * sum(bool(_CYRILLIC.search(word)) for word in words) < max(len(words), 1):
        return Language.EN
    kazakh = sum(bool(_KAZAKH.search(word) or _KAZAKH_WORD.fullmatch(word)) for word in words)
    russian = sum(bool(_RUSSIAN_WORD.fullmatch(word)) for word in words)
    return Language.KZ if kazakh > russian else Language.RU  # a Kazakh name alone decides nothing


def parts_of(text: str) -> list[str]:
    """ "заём" becomes "=заем", "  з", " за", "зае", "аем", "ем ": the beginning of a word counts more."""
    folded = text.lower().replace("ё", "е").translate(_LATIN_I)
    parts: list[str] = []
    for word in _WORD.findall(folded):
        padded = f"  {word} "
        parts.append(f"={word}")
        parts += [padded[start : start + 3] for start in range(len(padded) - 2)]
    return parts


class KeywordIndex:
    """The passages of one language in memory."""

    def __init__(self, texts: Sequence[str]) -> None:
        self._size = len(texts)
        self._parts: dict[str, int] = {}
        passages, numbers, counts = array("i"), array("i"), array("f")
        lengths = np.zeros(max(len(texts), 1), dtype=np.float32)
        for position, text in enumerate(texts):
            found = Counter(parts_of(text))
            lengths[position] = found.total()
            for part, count in found.items():
                passages.append(position)
                numbers.append(self._parts.setdefault(part, len(self._parts)))
                counts.append(count)
        by_part = np.argsort(np.asarray(numbers), kind="stable")
        ordered = np.asarray(numbers)[by_part]
        self._passages = np.asarray(passages)[by_part]
        self._starts = np.searchsorted(ordered, np.arange(len(self._parts) + 1))

        frequency = np.diff(self._starts)
        rarity = np.log(1 + (self._size - frequency + 0.5) / (frequency + 0.5))
        times = np.asarray(counts)[by_part]
        length = 1 - _LENGTH + _LENGTH * lengths / max(float(lengths.mean()), 1.0)
        damped = times * (_SATURATION + 1) / (times + _SATURATION * length[self._passages])
        self._weights = (rarity[ordered] * damped).astype(np.float32)

    def scores(self, query: str) -> NDArray[np.float32]:
        """How much of the query each passage covers, from 0 to 1. Rare parts count more.

        The highest possible score belongs to an imagined passage that matches every part as well as any
        real one does. Compared with the best real passage instead, a poor match would look like a perfect
        one whenever nothing better exists.
        """
        total = np.zeros(self._size, dtype=np.float32)
        possible = 0.0
        for part in set(parts_of(query)):
            number = self._parts.get(part)
            if number is not None:
                found = slice(self._starts[number], self._starts[number + 1])
                total[self._passages[found]] += self._weights[found]  # a passage occurs once for a part
                possible += float(self._weights[found].max())
        return total / possible if possible else total
