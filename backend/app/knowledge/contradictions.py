"""Do the Russian and the Kazakh text of an article contradict each other? Both are official.

Without understanding the words, only numbers can be compared, and only those that both texts write as digits.
So the rule is strict: each text has to name a number that the other one does not. In all editions since 2024,
43,040 pairs of texts, it found one article, and rightly: by the Russian text of art. 178 of the Labour Code
the ban on lockouts has an exception in art. 52, by the Kazakh text in art. 51.
"""

import re

from app.knowledge.act import REMOVED

_NUMBER = re.compile(r"(?<![\w-])\d+(?:-\d+)*")
_DASH = re.compile(r"(?<=\d)\s?[–—−‑]\s?(?=\d)")
_NOTE = re.compile(REMOVED, re.IGNORECASE)


def contradict(first: str, second: str) -> bool:
    in_first, in_second = _numbers(first), _numbers(second)
    return bool(in_first - in_second and in_second - in_first)


def _numbers(text: str) -> set[str]:
    found: set[str] = set()
    for line in text.splitlines():
        if _NOTE.search(line):
            continue  # "5. Исключен Законом РК от 25.03.2011 № 421-IV": often printed in one language only
        for number in _NUMBER.findall(_DASH.sub("-", line)):
            first, *others = number.split("-")
            # "925-928" is a range, which the other text may write as "925, 928". "27-1" is one article.
            is_range = len(others) == 1 and int(first) < int(others[0])
            found.update((first, *others) if is_range else (number,))
    return found
