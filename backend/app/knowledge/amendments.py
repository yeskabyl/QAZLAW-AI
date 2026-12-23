"""When a new wording starts to apply, if the source prints it before that day.

Normally an edition is dated with the day on which its changes take effect, and later changes are only
announced in a remark. Laws that start ten days after their publication are different: the source prints
their wording at once, in an edition dated with the day on which the law was signed. The numbers behind
this are in docs/source-audit-adilet.md.
"""

import re
from collections.abc import Iterable
from datetime import date, timedelta

from app.schemas.base import NonEmpty, Schema

# Ten days, and time for the publication. For laws that start later the source waits.
_RECENT = timedelta(days=45)

_DATE = r"\d{2}\.\d{2}\.\d{4}"
# "от 14.07.2026 № 350-VIII (вводится в действие ...)", "ҚР 14.07.2026 № 350-VIII (алғашқы ...)"
_AMENDMENT = re.compile(
    rf"(?P<adopted>{_DATE})\s*(?:№|N)\s*(?P<number>\d+-[IVXІХ]+)[^()]{{0,20}}"
    r"\((?P<start>[^()]*(?:\([^()]*\)[^()]*)*)\)"
)
_ON_DATE = re.compile(rf"\b[сc]\s*(?P<ru>{_DATE})|(?P<kz>{_DATE})\s*бастап")
_AFTER_DAYS = re.compile(
    r"по истечении (?P<ru>[а-я ]+?) календарных дн|күнтізбелік (?P<kz>[а-яі ]+?) күн\w* өт"
)
_AFTER_MONTHS = re.compile(r"по истечении (?P<ru>[а-я]+) месяцев|кейін (?P<kz>[а-яі ]+?) ай өт")
_AT_ONCE = re.compile(r"в действие со дня его первого официального|жарияланған күнінен бастап қолданысқа")

# Such a footnote announces a change. The printed text does not have it yet.
_PLANNED = re.compile(r"предусматрива|көзделген", re.IGNORECASE)
_CYRILLIC_DIGITS = str.maketrans("ІХ", "IX")  # Roman numbers are sometimes typed with these letters

_DAYS = {"десяти": 10, "он": 10, "двадцати одного": 21, "жиырма бір": 21, "тридцати": 30, "отыз": 30}
_DAYS |= {"шестидесяти": 60, "алпыс": 60, "девяноста": 90, "тоқсан": 90}
_MONTHS = {"двух": 2, "екі": 2, "трех": 3, "үш": 3, "шести": 6, "алты": 6, "двенадцати": 12, "он екі": 12}


class Amendment(Schema):
    """A law that changed an article, as the publisher's footnote names it."""

    number: NonEmpty  # "350-VIII"
    adopted: date
    start: NonEmpty  # the publisher's words about when the change takes effect


def recent_amendments(footnotes: Iterable[str], edition_date: date) -> tuple[Amendment, ...]:
    """The laws that were adopted so shortly before the edition that they may not apply yet."""
    found = (
        Amendment(
            number=item["number"].translate(_CYRILLIC_DIGITS),
            adopted=_day(item["adopted"]),
            start=item["start"].strip(),
        )
        for text in footnotes
        if not _PLANNED.search(text)
        for item in _AMENDMENT.finditer(text)
        if item["start"].strip()
    )
    return tuple(dict.fromkeys(item for item in found if item.adopted >= edition_date - _RECENT))


def fixed_start(start: str) -> date | None:
    """The day that the words state directly, as in "вводится в действие с 01.01.2027"."""
    found = _ON_DATE.search(start)
    return _day(found["ru"] or found["kz"]) if found else None


def first_day(start: str, published: date) -> date | None:
    """The first day on which a change applies. None if the words fit no rule.

    The day of publication is not counted, so a period of ten days after 10 July ends with 20 July and
    the law applies from 21 July. The source counts months in the same way.
    """
    if found := _AFTER_DAYS.search(start):
        days = _DAYS.get(found["ru"] or found["kz"])
        return published + timedelta(days=days + 1) if days else None
    if found := _AFTER_MONTHS.search(start):
        months = _MONTHS.get(found["ru"] or found["kz"])
        return _months_later(published + timedelta(days=1), months) + timedelta(days=1) if months else None
    return published if _AT_ONCE.search(start) else None


def _months_later(day: date, months: int) -> date:
    years, month = divmod(day.month - 1 + months, 12)
    first = date(day.year + years, month + 1, 1)
    last = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    return min(last, first + timedelta(days=day.day - 1))


def _day(text: str) -> date:
    day, month, year = map(int, text.split("."))
    return date(year, month, day)
