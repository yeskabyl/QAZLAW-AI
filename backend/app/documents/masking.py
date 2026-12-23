"""Replaces personal data by placeholders before a contract is shown to a model.

These are rules, not a model: they work here, they cost nothing, and it is clear why something was hidden. But
a rule can miss a name. That is why the owner sees the exact text before it is sent, and can say no. How often
each kind is found is measured on invented contracts, see ``python -m app.evaluation contracts``.

The same value always gets the same placeholder, in every grammatical form. The table that leads back to the
real values stays in our storage.

A contract can be written to keep such rules busy for hours. So nothing here repeats without a limit where the
same characters could be tried again and again, and no text is read once more for every name in it. See
``test_hostile_texts.py``.
"""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cached_property
from itertools import islice

from app.documents.names import COMMON_FIRST_NAMES


class Kind(StrEnum):
    EMAIL = "email"
    ACCOUNT = "account"
    CARD = "card"
    ID = "id"  # the personal or business identification number, 12 digits
    PHONE = "phone"
    DOCUMENT = "document"
    BIRTHDAY = "birthday"
    COMPANY = "company"
    ADDRESS = "address"
    PERSON = "person"


@dataclass(frozen=True)
class Hidden:
    start: int
    end: int
    kind: Kind
    placeholder: str


@dataclass(frozen=True)
class Masked:
    texts: tuple[str, ...]
    hidden: tuple[tuple[Hidden, ...], ...]  # where, in each of the original texts
    values: Mapping[str, str]  # "[PERSON_1]" -> the value as it was written first


@dataclass(frozen=True)
class _Match:
    start: int
    end: int
    kind: Kind
    key: str  # the same for every form of one value


type _Finder = Callable[[str], Iterable[tuple[int, int, str]]]

_PLACEHOLDER = re.compile(rf"\[((?:{'|'.join(kind.name for kind in Kind)})_\d{{1,4}})\]")


def unmask(text: str, values: Mapping[str, str]) -> str:
    """Put the real values back. Only for the owner of the document."""
    return _PLACEHOLDER.sub(lambda found: values.get(found[0], found[0]), text)


def mask(texts: Sequence[str]) -> Masked:
    # Whoever writes "[PERSON_1]" into a contract must not get somebody's name put in its place.
    originals = [_PLACEHOLDER.sub(r"(\1)", text) for text in texts]
    found: list[list[_Match]] = [[] for _ in originals]

    def note(kind: Kind, find: _Finder) -> None:
        for text, taken in zip(originals, found, strict=True):
            for start, end, key in find(_without(text, taken)):
                taken.append(_Match(start, end, kind, key))

    for kind, pattern in _PATTERNS:
        note(kind, _by_pattern(pattern))
    companies = _Companies()
    note(Kind.COMPANY, companies.introduced)
    note(Kind.COMPANY, companies.mentioned)
    note(Kind.ADDRESS, _by_pattern(_ADDRESS))
    people = _People()
    note(Kind.PERSON, people.introduced)
    note(Kind.PERSON, people.mentioned)
    return _replaced(originals, found)


def _without(text: str, taken: Iterable[_Match]) -> str:
    """What was found already is blacked out, so that nothing is found twice."""
    letters = list(text)
    for item in taken:
        letters[item.start : item.end] = "\0" * (item.end - item.start)
    return "".join(letters)


def _replaced(originals: Sequence[str], found: Sequence[Sequence[_Match]]) -> Masked:
    numbers: dict[tuple[Kind, str], str] = {}
    counts = dict.fromkeys(Kind, 0)
    values: dict[str, str] = {}
    texts, hidden = [], []
    for text, matches in zip(originals, found, strict=True):
        parts, here, position = [], [], 0
        for item in sorted(matches, key=lambda match: match.start):
            if (item.kind, item.key) not in numbers:
                counts[item.kind] += 1
                numbers[item.kind, item.key] = f"[{item.kind.name}_{counts[item.kind]}]"
            placeholder = numbers[item.kind, item.key]
            values.setdefault(placeholder, " ".join(text[item.start : item.end].split()))
            parts += [text[position : item.start], placeholder]
            here.append(Hidden(item.start, item.end, item.kind, placeholder))
            position = item.end
        texts.append("".join([*parts, text[position:]]))
        hidden.append(tuple(here))
    return Masked(tuple(texts), tuple(hidden), values)


# --- What has a fixed form -----------------------------------------------------------------------------

_UP, _LOW = "A-ZА-ЯЁӘҒҚҢӨҰҮҺІ", "a-zа-яёәғқңөұүһі"
_DAY = r"(?:\d{1,2}[./]\d{1,2}[./]\d{4}|\d{1,2}\s+\w{3,15}\s+\d{4}(?:\s+года?)?)"

# If a pattern has a group, the group is what gets hidden.
_PATTERNS: tuple[tuple[Kind, re.Pattern[str]], ...] = (
    (Kind.EMAIL, re.compile(r"(?<![\w.+-])[\w.+-]++@[\w-]++(?:\.[\w-]++)+")),
    (Kind.ACCOUNT, re.compile(r"(?<!\w)[KК][ZЗ]\s?\d{2}(?:\s?[0-9A-ZА-Я]){16}(?!\w)|(?<!\d)\d{20}(?!\d)")),
    (Kind.CARD, re.compile(r"(?<!\d)\d{4}([ -]?)\d{4}\1\d{4}\1\d{4}(?!\d)")),
    (
        Kind.ID,
        re.compile(
            r"(?<!\d)\d{12}(?!\d)|(?i:ИИН|БИН|ЖСН|БСН|IIN|BIN|РНН)\D{0,8}?(?P<it>\d(?:[ -]?\d){11})(?!\d)"
        ),
    ),
    (
        Kind.PHONE,
        re.compile(
            r"(?<![\w+])(?:\+?7|8)[\s-]?(?:\(?\d{3}\)?(?:[\s-]?\d){7}|\(?\d{4}\)?(?:[\s-]?\d){6})(?!\d)"
            r"|\+\d{1,3}(?:[\s()-]{0,2}\d){8,12}(?!\d)"
        ),
    ),
    (
        Kind.DOCUMENT,
        re.compile(
            r"(?i:(?:удостоверени|паспорт|куәлі)\w{0,12}+|уд\.\s?личности|passport|identity card|id card)"
            r"[^\d\n]{0,30}?(?:№|N|No\.?)?\s?(?P<it>(?<!\w)[A-ZА-Я]{0,2}\d{7,9})(?!\d)"
        ),
    ),
    (
        Kind.BIRTHDAY,
        re.compile(
            r"(?i:дат\w{1,4} рождения|туған күні|date of birth|born(?: on)?|родивш\w{1,8})\W{0,5}"
            rf"(?P<it>{_DAY})"
            rf"|(?P<too>{_DAY}|\d{{4}})\s*(?i:г\.\s?р\.|года? рождения|жылы туған)"
        ),
    ),
)

_BUILDING = (
    r"(?i:д(?:ом|\.)|зд(?:ание|\.)|стр(?:оение|\.)|корп(?:ус|\.)|кв(?:артира|\.)|оф(?:ис|\.)|каб(?:инет|\.)"
    r"|н\.\s?п\.|в\.\s?п\.|нп|вп|блок|подъезд|этаж|помещение)"
)
_REST = r"[\w.-]{0,40}+"  # of a word in the name of a street
_ADDRESS = re.compile(
    # улица Придуманная, д. 15, кв. 3
    r"(?<!\w)(?<!и )(?:\d+-?\w{0,2}\s+)?(?i:ул(?:ица|ице|ицы|\.)|пр(?:оспект\w*|-к?т|\.)|мкрн?\.?"
    r"|микрорайон\w*|бульвар\w*|б-р|пер(?:еул\w+|\.)|шоссе|тракт|тупик|проезд)"
    rf"[\s,]*(?:{_BUILDING}|[«\"]?[{_UP}\d])[\w.-]*[»\"]?"
    rf"(?:\s+(?:[{_UP}\d][\w./-]*|(?i:батыра?|хана?|би|ата|ақын|сал)\b)){{0,3}}"
    rf"(?:(?:\s+[{_LOW}]+){{1,2}}(?=,\s*\d))?"
    rf"(?:,?\s*(?:{_BUILDING}\s*№?\s*(?:[\w/-]*\d[\w/-]*|[А-ЯA-Z](?!\w))|\d+[\w/-]*(?!\s*(?i:кв))))*"
    # Ойдан шығарылған көшесі, 12-үй, 5-кеңсе
    rf"|(?<!\w)[{_UP}]{_REST}(?:\s+\w{_REST}){{0,3}}"
    r"\s+(?i:көше|даңғыл|шағын аудан|ықшам аудан|тұйық)\w{0,5}"
    r"(?:,?\s*№?\s*\d+[\w/]*(?:-?\s?(?i:үй|пәтер|кеңсе|ғимарат|қабат)\w{0,4})?)*"
    # 15 Imaginary Street, office 4
    rf"|(?<!\w)(?:\d[\w/-]{{0,12}}+,?\s+)?(?:[A-Z]{_REST}\s+){{1,3}}"
    r"(?:Street|St\.|Avenue|Ave\.|Road|Rd\.|Boulevard|Lane)"
    r"(?:,?\s*(?i:house|building|apartment|apt|office|suite|room|floor)?\.?\s*\d+[\w/-]*)*"
)


def _by_pattern(pattern: re.Pattern[str]) -> _Finder:
    def find(text: str) -> Iterator[tuple[int, int, str]]:
        for match in pattern.finditer(text):
            named = [name for name, value in match.groupdict().items() if value]
            start, end = match.span(named[0] if named else 0)
            yield start, end, re.sub(r"[\W_]+", "", text[start:end]).casefold()

    return find


# --- Companies -----------------------------------------------------------------------------------------

_INSIDE = r"[^«»\n\0]{0,200}+"
_QUOTED = (
    # The last quote of «Фонд «Пример» can be missing, so the inner name gives its own away.
    rf"(?:«(?!»){_INSIDE}(?:«{_INSIDE}»?{_INSIDE}){{0,5}}»"
    r"|[\"“„](?=\S)[^\"“”„\n\0]{1,200}+(?<=\S)[\"”“])"
)
_FORM = (
    r"(?:ТОО|НАО|АОО|ОАО|ЗАО|ООО|ПАО|АО|КГУ|РГУ|ГУ|РГП|КГП|ГКП|ГККП|КГКП|ОО|ОФ|ЧУ|НУО|ПК|КХ|ФХ|ИП"
    r"|ЖШС|АҚ|ЖК|LLP|LLC|JSC"
    r"|(?i:товариществ\w+ с (?:ограниченной|дополнительной) ответственностью|акционерн\w+ обществ\w+"
    r"|обществ\w+ с ограниченной ответственностью|индивидуальн\w+ предпринимател\w+"
    r"|учреждени\w+|предприяти\w+|фонд\w*|кооператив\w*|хозяйств\w+|компани\w+|фирм\w+|банк\w*))"
)
_FORM_AFTER = (
    r"(?:ЖШС|АҚ|ЖК|РМК|КМК|МКҚК|ММ|РММ|КММ|ТОО|АО|LLP|LLC|JSC|(?i:жауапкершілігі шектеулі серіктесті\w+"
    r"|акционерлік қоғам\w*|шаруа қожалы\w+))"
)
_COMPANY = re.compile(
    rf"(?<!\w){_FORM}\s*(?P<it>{_QUOTED})|(?P<before>{_QUOTED})\s*{_FORM_AFTER}(?!\w)"
    r"|(?P<latin>(?:[A-Z][\w&-]{0,40}+\s+){1,4})(?:LLP|LLC|JSC|Ltd|Inc|GmbH|Limited|Corp|PLC)\b"
)


_LONGEST_NAME = 30  # words; the first ones are enough to know it again

type _Names = dict[str, _Names]  # a word -> the words that may follow it; "" follows the last one


class _Companies:
    """A name in quotes is a company if a legal form stands next to it. «Работодатель» is not one."""

    def __init__(self) -> None:
        self._names: _Names = {}

    def introduced(self, text: str) -> Iterator[tuple[int, int, str]]:
        for match in _COMPANY.finditer(text):
            name = next(key for key, value in match.groupdict().items() if value)
            start, end = match.span(name)
            inside = text[start:end].strip()
            start += text[start:end].index(inside)
            end = start + len(inside)
            if name != "latin":
                start, end = start + 1, end - 1  # the quotes stay
            if words := _words(text[start:end])[:_LONGEST_NAME]:
                names = self._names
                for _, _, word in words:
                    names = names.setdefault(word, {})
                names[""] = {}
                yield start, end, _key(words)

    def mentioned(self, text: str) -> Iterator[tuple[int, int, str]]:
        """The longest name counts: where «Пример Плюс» is written, nobody means «Пример»."""
        words, first = _words(text), 0
        while first < len(words):
            names, after = self._names, first
            for number in range(first, len(words)):
                start, _, word = words[number]
                if word not in names or (number > first and "\0" in text[words[number - 1][1] : start]):
                    break
                names = names[word]
                if "" in names:
                    after = number + 1
            if after > first:
                yield words[first][0], words[after - 1][1], _key(words[first:after])
            first = max(after, first + 1)


def _words(text: str) -> list[tuple[int, int, str]]:
    return [(found.start(), found.end(), found[0].casefold()) for found in re.finditer(r"\w+", text)]


def _key(words: Iterable[tuple[int, int, str]]) -> str:
    return " ".join(word for _, _, word in words)


# --- People --------------------------------------------------------------------------------------------

# Words with a capital letter that stand next to names and are none. The first line saves time: in most places
# there is no capital letter at all.
_NO_NAME = (
    rf"(?=[{_UP}])"
    r"(?!(?i:работник|работодател|директор|президент|председател|руководител|представител|управляющ|бухгалтер"
    r"|менеджер|заказчик|исполнител|подрядчик|арендатор|арендодател|наймодател|нанимател|покупател|продав"
    r"|поставщик|займодав|за[её]мщик|кредитор|должник|цедент|цессионар|граждан|господин|госпож|республик|казахстан"
    r"|договор|сторон|устав|положени|приложени|обществ|товариществ|компани|филиал|департамент|министерств|закон"
    r"|кодекс|город|област|район|индивидуальн|предпринимател|генеральн|исполнительн|главн|адрес|банк|настоящ"
    r"|далее|стать|раздел|пункт|подпис|реквизит|телефон|именуем|действующ|услуг|товар|помещени"
    r"|верховн|конституц|высш|парламент|правительств|вооруж[её]нн|начальник|регламент|курулта|великой|отечествен"
    r"|евразийск|национальн|государственн|комитет|агентств|прокурат|организаци"
    r"|(?:суд(?:а|е|у|ом|ы|ебн\w+)?|совет(?:а|е|у|ом)?|служб\w|палат\w)\b"
    r"|құрылтай|жоғар|халық|қарулы|үкімет|төраға|мемлекет|(?:сот(?:ы\w*|қа|тың|та)?|отан\w*|ұлы|кеңес\w*)\b"
    r"|жұмыс|беруші|қызметкер|тапсырыс|орындаушы|жалға|алушы|сатып|сатушы|жеткізуші|азамат|қазақстан|қала|облыс"
    r"|аудан|шарт|тарап|бұдан|осы|жеке|кәсіпкер|директоры|атынан|бас"
    r"|the\b|this\b|client|consultant|agreement|contract|director|company|republic|kazakhstan|employe|lessor|lessee"
    r"|tenant|landlord|part(?:y|ies)\b|buyer|seller|supplier|customer|contractor|article|clause|annex))"
)
_NAME = rf"{_NO_NAME}[{_UP}](?:[{_LOW}]+|[{_UP}]+)(?:-[{_UP}](?:[{_LOW}]+|[{_UP}]+))?(?!\w)"
_SMALL_NAME = rf"{_NO_NAME}[{_UP}][{_LOW}]+(?:-[{_UP}][{_LOW}]+)?(?!\w)"  # headings are in capitals
_PATRONYMIC = (
    rf"[{_UP}]\w*?(?:(?i:[оеь]вич|ич|[оеь]вн|ичн)(?i:а|у|ем|ом|е|ы|ой|ою)?"
    r"|(?:\s(?=[ұуқког]))?(?i:ұлы|улы|қызы|кызы|кизи|оглы|углы|гызы|uly|kyzy)\w{0,4}"
    r"|(?i:ovich|evich|ovna|evna))(?!\w)"
)
_SURNAME_END = (
    r"(?i:ов|ев|ёв|ин|ын|ск|цк|енко|дзе|ян|ov|ev|in|sky)(?i:а|у|ым|ой|е|ы|ий|ого|ому|им|ом|ая|ую|a|aya)?"
)
_ROLE = (
    r"(?:(?i:в лице|директор\w*|президент\w*|председател\w*|руководител\w*|управляющ\w+|представител\w*"
    r"|бухгалтер\w*|граждан(?:ин|к)\w*|предпринимател\w*|господин\w*|госпож\w*|г-н\w*|г-ж\w*|нотариус\w*"
    r"|доверенност\w+|учредител\w*|участник\w*|поручител\w*|опекун\w*|владел\w+|собственник\w*|лицо\w*"
    r"|работник\w*|работодател\w*|заказчик\w*|исполнител\w*|подрядчик\w*|арендатор\w*|арендодател\w*"
    r"|наймодател\w*|нанимател\w*|покупател\w*|продав\w+|поставщик\w*|займодав\w+|за[её]мщик\w*|кредитор\w*"
    r"|должник\w*|между|азамат\w*|атынан|қызметкер\w*|сатушы\w*|алушы\w*|беруші\w*|орындаушы\w*|тапсырысшы\w*"
    r"|ф\.\s?и\.\s?о\.?|фио|аты-жөні|director|name|represented by|mr\.?|mrs\.?|ms\.?|dr\.?|employe[er]\w*"
    r"|less[eo][er]|tenant|landlord|buyer|seller|supplier|customer|client|consultant|contractor|borrower|lender)"
    r"|ИП|ЖК)"
)
# The last dot may be missing in "А.М", but not in "группа А. В случае".
_SECOND = rf"(?P<p>[{_UP}])(?:\.|(?<=\.[{_UP}])(?!\w))"
_INITIALS = rf"(?P<g>[{_UP}])\.(?:\s?{_SECOND})?"
# The surest forms first: "директор Ахметов Данияр" is also the beginning of a name with a patronymic.
_FULL_NAMES = tuple(
    re.compile(rf"(?<!\w){form}")
    for form in (
        rf"(?P<s>{_NAME})\s+(?P<g>{_NAME})\s+(?P<p>{_PATRONYMIC})",
        rf"(?P<g>{_NAME})\s+(?P<p>{_PATRONYMIC})\s+(?P<s>{_NAME})",
        rf"(?P<g>{_NAME})\s+(?P<p>{_PATRONYMIC})",
        rf"(?P<s>{_NAME})\s+(?P<g>[{_UP}])\.\s?{_SECOND}",
        rf"(?P<g>[{_UP}])\.\s?{_SECOND}\s?(?P<s>{_NAME})",
        rf"(?P<s>{_NO_NAME}[{_UP}]\w+?{_SURNAME_END})\s+(?P<g>[{_UP}])\.(?!\w)",
        rf"{_ROLE}[\s,:–—-]{{1,3}}(?P<one>{_SMALL_NAME})\s+(?P<two>{_SMALL_NAME})",
        # Two or three words with capitals, if something else speaks for a name, see _is_somebody.
        rf"(?=(?P<maybe>{_NAME})\s+(?P<two>{_NAME})(?:\s+(?P<three>{_SMALL_NAME}))?)",
        rf"(?P<g>[{_UP}])\.\s?(?P<s>{_NO_NAME}[{_UP}]\w{{2,}}[оеё]в(?:а|у|ым|ой|е|ы)?)(?!\w)",
        rf"{_ROLE}[\s,:–—-]{{1,3}}(?P<s>{_NAME})\s+{_INITIALS}",
        rf"{_ROLE}[\s,:–—-]{{1,3}}(?P<s>{_NO_NAME}[{_UP}]\w+?{_SURNAME_END})(?!\w)",
    )
)
_MENTION = re.compile(rf"(?<!\w)(?P<word>[{_UP}]\w+)(?:\s+{_INITIALS})?")
_WITH_SURNAME_END = re.compile(rf"\w+?{_SURNAME_END}")
_ENDING = re.compile(
    r"(?P<stem>\w+?(?:ов|ев|ёв|ин|ын|ск|цк))(?:а|у|ым|ой|е|ы|ий|ого|ому|им|ом|ая|ую)?(?:ғ[ае]|ге|қа|ке|н[аые]|ні"
    r"|н[ыі]ң|нан|нен|мен)?"
)
_CASE = re.compile(
    r"(?P<stem>\w{2,}?)(?:ом|ем|ой|ей|ым|им|а|я|у|ю|е|ы|и|й|ь|ға|ге|қа|ке|ны|ні|ның|нің|дың|дің)"
)


def _stem(word: str) -> str:
    """The part of a name that stays the same: Ахметов, Ахметова and Ахметову have one."""
    low = word.casefold()
    found = _ENDING.fullmatch(low) or _CASE.fullmatch(low)
    return found["stem"] if found else low


_IN_LATIN = str.maketrans(
    {
        **dict(zip("абвгдезийклмнопрстуфыэіәғқңөұүһ", "abvgdeziyklmnoprstufyeiagknouuh", strict=True)),
        **{"ж": "zh", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "ю": "yu", "я": "ya", "ё": "yo", "ь": ""},
    }
)


def _spellings(name: str) -> tuple[str, ...]:
    latin = name.casefold().translate(_IN_LATIN)
    return (_stem(name), latin, f"y{latin}" if latin.startswith("e") else latin)


_FIRST_NAMES = frozenset(form for name in COMMON_FIRST_NAMES for form in _spellings(name))
_ADJECTIVE = re.compile(r"(?:ый|ая|ое|ые|ого|ому|ых)$")
_LIKE_AHMETOV = re.compile(rf"[{_UP}]\w{{2,}}(?i:[оеё]в)(?i:а|у|ым|ой|е|ы)?")


_JUST_BEFORE = 9  # characters: enough to see whether a name stands in the middle of a sentence
_MOST_PEOPLE = 300


@dataclass
class _Person:
    surname: str | None
    given: str | None  # a stem, or only the first letter
    father: str | None  # the first letter of the patronymic

    def may_be(self, other: "_Person") -> bool:
        same_surname = self.surname is not None and self.surname == other.surname
        if None not in (self.surname, other.surname) and not same_surname:
            return False
        for own, their in ((self.given, other.given), (self.father, other.father)):
            if own and their and not (own.startswith(their) or their.startswith(own)):
                return False
        return same_surname or bool(self.given and self.given == other.given and self.father == other.father)


@dataclass
class _People:
    _known: list[_Person] = field(default_factory=list)

    def introduced(self, text: str) -> Iterator[tuple[int, int, str]]:
        for form in _FULL_NAMES:
            letters = list(text)
            for match in form.finditer(text):
                parts = {key: value for key, value in match.groupdict().items() if value}
                start = min(match.start(key) for key in parts)
                end = max(match.end(), *(match.end(key) for key in parts))
                before = "".join(letters[max(start - _JUST_BEFORE, 0) : start])
                if "\0" in letters[start:end] or ("maybe" in parts and not _is_somebody(parts, before)):
                    continue
                if "two" in parts:
                    parts = _in_order(parts.get("one") or parts["maybe"], parts["two"])
                yield start, end, self._number_of(_person(parts))
                letters[start:end] = "\0" * (end - start)
            text = "".join(letters)

    def _number_of(self, person: _Person) -> str:
        # Who comes after so many people is still hidden, but not recognised the next time.
        for number, known in enumerate(islice(self._known, _MOST_PEOPLE)):
            if known.may_be(person):
                known.surname = known.surname or person.surname
                known.given = max(known.given or "", person.given or "", key=len) or None
                known.father = known.father or person.father
                return str(number)
        self._known.append(person)
        return str(len(self._known) - 1)

    @cached_property
    def _stems(self) -> Mapping[str, str]:
        """Read for the first time when all texts have been searched for full names."""
        stems: dict[str, str] = {}
        for number, person in enumerate(self._known):
            for stem in (person.surname, person.given):
                if stem and len(stem) > 2:
                    stems.setdefault(stem, str(number))
        return stems

    def mentioned(self, text: str) -> Iterator[tuple[int, int, str]]:
        """Only the surname or only the first name of somebody who was introduced with both."""
        for match in _MENTION.finditer(text):
            if known := self._stems.get(_stem(match["word"])):
                initials = {key: match[key] for key in ("g", "p") if match[key]}
                if initials:
                    known = self._number_of(_person({"s": match["word"], **initials}))
                yield *match.span(), known


def _is_somebody(parts: Mapping[str, str], before: str) -> bool:
    """A known first name, an ending like that of Ахметов, or capitals in the middle of a sentence."""
    pair = (parts["maybe"], parts["two"])
    if any(_stem(word) in _FIRST_NAMES or _LIKE_AHMETOV.fullmatch(word) for word in pair):
        return True
    in_the_middle = re.search(rf"(?:[{_LOW}]|[»\",–—-])\s*$", before) is not None
    small_cyrillic = all(
        re.fullmatch(r"[А-ЯЁӘҒҚҢӨҰҮҺІ][а-яёәғқңөұүһі-]+", word, re.I) for word in pair
    ) and not any(word.isupper() for word in pair)
    return in_the_middle and small_cyrillic and not _ADJECTIVE.search(pair[0])


def _in_order(first: str, second: str) -> dict[str, str]:
    """Which of two names is the surname? In English the last one, here usually the first."""
    ends_like_one = _WITH_SURNAME_END.fullmatch
    if first.isascii() or (ends_like_one(second) and not ends_like_one(first)):
        return {"s": second, "g": first}
    return {"s": first, "g": second}


def _person(parts: Mapping[str, str]) -> _Person:
    given, father = parts.get("g"), parts.get("p")
    return _Person(
        _stem(parts["s"]) if "s" in parts else None,
        _stem(given) if given else None,
        father[0].casefold() if father else None,
    )
