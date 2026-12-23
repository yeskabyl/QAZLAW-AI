"""What the publisher's remarks inside an act mean for the text they stand next to.

The rules are literal and come from all remarks in the acts we import. A remark that fits no rule is
``UNKNOWN``: the article then counts as unconfirmed, and the import report asks a person to look at it.
"""

import re
from datetime import date
from enum import StrEnum

from app.schemas.legal import Notice


class NoticeKind(StrEnum):
    TABLE_OF_CONTENTS = "table_of_contents"  # where to find the contents; says nothing about the text
    START_OF_ACT = "start_of_act"
    NEW_ARTICLE = "new_article"  # an article will be added; the printed ones stay as they are
    CHANGE_ON_DATE = "change_on_date"
    CHANGE_WITHOUT_DATE = "change_without_date"
    STARTS_LATER = "starts_later"  # applies only after another law does, or by a special rule
    SUSPENDED = "suspended"
    LIMITED = "limited"  # this wording applies only to some, for example to larger villages
    COURT_REVIEW = "court_review"
    COURT_RULING = "court_ruling"
    COURT_CONFIRMED = "court_confirmed"  # found constitutional as it is printed
    UNKNOWN = "unknown"


# About the act as a whole, or about nothing that a reader of one article needs.
NOT_ABOUT_AN_ARTICLE = frozenset(
    {NoticeKind.TABLE_OF_CONTENTS, NoticeKind.START_OF_ACT, NoticeKind.NEW_ARTICLE}
)

_LABEL = re.compile(
    r"^(?:Примечани[ея]\s+(?:ИЗПИ|РЦПИ)\s*[!.]?"
    r"|(?:ЗҚАИ|РҚАО)\s*-?\s*н[ыі][ңн]\s+ескерт\w*\s*[!.]?"
    r"|Ескертпе\s*[!.]"
    r"|Вниманию\s+пользователей\s*[!.]?|Қолданушылар(?:дың)?\s+назарына\s*[!.]?)\s*",
    re.IGNORECASE,
)
_COURT = re.compile(r"Конституционн\w+ Суд|Конституциялық Сот", re.IGNORECASE)
_STARTS_ALONE = re.compile(
    r"^(?:(?:См\.\s*)?нормативн\w+ постановлени|ҚР Конституциялық Сот|Конституционным Судом)", re.IGNORECASE
)
_ON_DATE = re.compile(
    r"(?:вводится в действие|вступает в силу)\s+[сc]\s*(?P<ru>\d{2}\.\d{2}\.\d{4})"
    r"|(?P<kz>\d{2}\.\d{2}\.\d{4})\s*бастап\s+(?:қолданысқа\s+енгізіледі|күшіне\s+енеді)",
    re.IGNORECASE,
)
_PLANNED = re.compile(r"предусматрива|предусмотрен|көзделген", re.IGNORECASE)
_LEFT_OUT = re.compile(r"текст исключен|мәтін алып тасталды", re.IGNORECASE)

# The first rule that fits decides.
_RULES: tuple[tuple[NoticeKind, re.Pattern[str]], ...] = tuple(
    (kind, re.compile(pattern, re.IGNORECASE))
    for kind, pattern in (
        (
            NoticeKind.TABLE_OF_CONTENTS,
            r"создано (?:Содержание|Оглавление)|Оглавление исключено|мазмұнды жасады",
        ),
        (NoticeKind.COURT_REVIEW, r"начато производство по проверке|тексеру жөнінде іс жүргізу"),
        (NoticeKind.SUSPENDED, r"приостановлен|тоқтатыла тұр"),
        (
            NoticeKind.START_OF_ACT,
            r"^(?:Настоящий \w+ )?Вводится в действие с \d"
            r"|^Введен\w* в действие постановлением"
            r"|^Порядок (?:введения в действие|вступления в силу)(?: настоящего \w+(?: РК)?)?\s*см"
            r"|^(?:Осы|ҚР) (?:Заңының|Заңның|Кодекстің|Конституцияның) "
            r"(?:қолданысқа енгізілу|күшіне ену) тәртібін"
            r"|^Осы (?:Заң|Кодекс) .{0,40}бастап қолданысқа енгізіледі"
            r"|қаулысымен қолданысқа енгізілді",
        ),
        (NoticeKind.NEW_ARTICLE, r"дополнить стать(?:ей|ями)|\d-бап(?:пен|тармен) толықтыру"),
        (NoticeKind.LIMITED, r"[Дд]анная редакция .{0,60}действует|осы редакциясы"),
        (
            NoticeKind.STARTS_LATER,
            r"[Пп]орядок введения в действие|қолданысқа енгізілу тәртібін"
            r"|вводится в действие после введения|енгізілгеннен кейін қолданысқа енгізіледі - ҚР",
        ),
    )
)


def without_label(text: str) -> str | None:
    """The remark without its label "Publisher's note!", or None if it has no label."""
    found = _LABEL.match(text)
    return text[found.end() :].strip() if found else None


def starts_a_remark(text: str) -> bool:
    """Rulings of the Constitutional Court have no label and can follow each other line by line."""
    return bool(_STARTS_ALONE.match(text))


def classify(text: str) -> NoticeKind:
    if _COURT.search(text):
        return _court(text)
    planned = _PLANNED.search(text)
    if planned and not re.search(r"дополнить стать|\d-бап(?:пен|тармен) толықтыру", text, re.IGNORECASE):
        return NoticeKind.CHANGE_ON_DATE if _ON_DATE.search(text) else NoticeKind.CHANGE_WITHOUT_DATE
    if _LEFT_OUT.search(text) and _ON_DATE.search(text):
        return NoticeKind.CHANGE_ON_DATE  # a part that is not printed yet
    return next((kind for kind, rule in _RULES if rule.search(text)), NoticeKind.UNKNOWN)


def _court(text: str) -> NoticeKind:
    if re.search(r"начато производство|іс жүргізу", text, re.IGNORECASE):
        return NoticeKind.COURT_REVIEW
    confirmed = re.search(r"признан\w* соответствующ|сәйкес келеді деп танылды", text, re.IGNORECASE)
    with_reading = re.search(r"истолковани|түсіндірме", text, re.IGNORECASE)
    refused = re.search(r"не соответствующ|сәйкес келмейді", text, re.IGNORECASE)
    if confirmed and not with_reading and not refused:
        return NoticeKind.COURT_CONFIRMED
    return NoticeKind.COURT_RULING


def to_notice(text: str) -> Notice:
    kind = classify(text)
    starts = None
    if kind is NoticeKind.CHANGE_ON_DATE and (found := _ON_DATE.search(text)):
        day, month, year = map(int, (found["ru"] or found["kz"]).split("."))
        starts = date(year, month, day)
    return Notice(text=text, effective_from=starts, only_information=kind is NoticeKind.COURT_CONFIRMED)
