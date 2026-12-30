"""Names of statuses, risks, sections and reasons in the three languages.

The schemas hold codes. Whatever a reader sees instead of a code is written here and nowhere else. The Kazakh
texts have not been proofread by a native speaker yet.
"""

from collections.abc import Mapping
from enum import StrEnum

from app.schemas.base import Language
from app.schemas.claims import StatementStatus
from app.schemas.contract import Clause, Confidence, FindingKind, RiskLevel
from app.schemas.legal import CurrencyCheck, CurrencyReason
from app.schemas.report import SectionKind

_RU, _KZ, _EN = Language.RU, Language.KZ, Language.EN

type Names = Mapping[Language, str]


def _names(ru: str, kz: str, en: str) -> Names:
    return {_RU: ru, _KZ: kz, _EN: en}


class Doubt(StrEnum):
    """Why a statement is shown as not confirmed."""

    NOT_IN_FORCE = "not_in_force"
    CURRENCY_UNCONFIRMED = "currency_unconfirmed"
    UNOFFICIAL_LANGUAGE = "unofficial_language"
    NOT_CHECKED = "not_checked"
    CHECK_UNFINISHED = "check_unfinished"
    PARTIAL_SUPPORT = "partial_support"
    CONFLICT = "conflict"
    BUILDS_ON_DOUBT = "builds_on_doubt"


class Heading(StrEnum):
    """Words around the report in the exported file."""

    REPORT = "report"
    QUESTION = "question"
    AS_OF = "as_of"
    CREATED = "created"
    MADE_BY_AI = "made_by_ai"
    FINDINGS = "findings"
    CLAUSES = "clauses"
    FOR_A_LAWYER = "for_a_lawyer"
    STATEMENTS = "statements"
    SOURCES = "sources"
    ARTICLE = "article"
    EDITION = "edition"
    CONTRACT = "contract"
    FRAGMENT = "fragment"
    NOT_REVIEWED = "not_reviewed"
    CLOSE = "close"
    CHANGED = "changed"
    BASED_ON = "based_on"
    LIMITS = "limits"
    WITHHELD = "withheld"


HEADINGS: Mapping[Heading, Names] = {
    Heading.REPORT: _names("Отчёт QAZLAW AI", "QAZLAW AI есебі", "QAZLAW AI report"),
    Heading.QUESTION: _names("Запрос", "Сұрау", "Request"),
    Heading.AS_OF: _names("Законодательство на дату", "Заңнама мына күнгі", "Law as of"),
    Heading.CREATED: _names("Отчёт создан", "Есеп жасалды", "Report created"),
    Heading.MADE_BY_AI: _names(
        "Этот отчёт создан с помощью искусственного интеллекта.",
        "Бұл есеп жасанды интеллект көмегімен жасалған.",
        "This report was made with artificial intelligence.",
    ),
    Heading.FINDINGS: _names("Замечания к договору", "Шарт бойынша ескертулер", "Findings on the contract"),
    Heading.CLAUSES: _names("Пункты", "Тармақтар", "Clauses"),
    Heading.FOR_A_LAWYER: _names("Вопрос юристу", "Заңгерге сұрақ", "Question for a lawyer"),
    Heading.STATEMENTS: _names("На чём основан отчёт", "Есеп неге негізделген", "What the report rests on"),
    Heading.SOURCES: _names("Источники", "Дереккөздер", "Sources"),
    Heading.ARTICLE: _names("статья {number}", "{number}-бап", "article {number}"),
    Heading.EDITION: _names("Редакция от {day}.", "{day} күнгі редакция.", "Edition of {day}."),
    Heading.CONTRACT: _names("Договор по пунктам", "Шарт тармақтар бойынша", "The contract clause by clause"),
    Heading.FRAGMENT: _names("фрагмент {number}", "{number}-үзінді", "fragment {number}"),
    Heading.NOT_REVIEWED: _names("пункт не проверен", "тармақ тексерілмеген", "this clause was not reviewed"),
    Heading.CLOSE: _names("Близкие по смыслу статьи", "Мағынасы жақын баптар", "Articles close in meaning"),
    Heading.CHANGED: _names(
        "С тех пор эта статья изменилась.",
        "Содан бері бұл бап өзгерді.",
        "This article has changed since then.",
    ),
    Heading.BASED_ON: _names(
        "Основано на утверждениях: {numbers}",
        "Мына тұжырымдарға негізделген: {numbers}",
        "Based on statements: {numbers}",
    ),
    Heading.LIMITS: _names("Ограничения отчёта", "Есептің шектеулері", "Limits of this report"),
    Heading.WITHHELD: _names(
        "Текст скрыт: в нём названа статья или ссылка, которой нет в источниках.",
        "Мәтін жасырылды: онда дереккөздерде жоқ бап немесе сілтеме аталған.",
        "Text withheld: it names an article or a link that is not in the sources.",
    ),
}

STATUSES: Mapping[StatementStatus, Names] = {
    StatementStatus.VERIFIED_FACT: _names(
        "Проверено по тексту закона", "Заң мәтіні бойынша тексерілді", "Checked against the law"
    ),
    StatementStatus.INTERPRETATION: _names("Толкование", "Түсіндірме", "Interpretation"),
    StatementStatus.ASSUMPTION: _names("Предположение", "Болжам", "Assumption"),
    StatementStatus.MISSING_INFORMATION: _names("Не хватает данных", "Дерек жетіспейді", "Facts are missing"),
    StatementStatus.UNCONFIRMED: _names("Не подтверждено", "Расталмаған", "Not confirmed"),
    StatementStatus.REJECTED: _names("Отклонено", "Қабылданбады", "Rejected"),
}

# For a paragraph in the Writer's own words. Nobody compared these words with the law, only the statements
# behind them, so they must not carry the label of a statement.
BASED_ON: Mapping[StatementStatus, Names] = {
    StatementStatus.VERIFIED_FACT: _names(
        "Основано на проверенном по тексту закона",
        "Заң мәтіні бойынша тексерілгенге негізделген",
        "Based on what was checked against the law",
    ),
    StatementStatus.INTERPRETATION: _names(
        "Основано на толковании", "Түсіндірмеге негізделген", "Based on an interpretation"
    ),
    StatementStatus.ASSUMPTION: _names(
        "Основано на предположении", "Болжамға негізделген", "Based on an assumption"
    ),
    StatementStatus.MISSING_INFORMATION: _names("Не хватает данных", "Дерек жетіспейді", "Facts are missing"),
    StatementStatus.UNCONFIRMED: _names(
        "Основано на неподтверждённом",
        "Расталмаған тұжырымға негізделген",
        "Based on something that is not confirmed",
    ),
    StatementStatus.REJECTED: _names("Отклонено", "Қабылданбады", "Rejected"),
}

DOUBTS: Mapping[Doubt, Names] = {
    Doubt.NOT_IN_FORCE: _names(
        "на эту дату норма не действовала",
        "бұл күні норма қолданылмаған",
        "the provision was not in force on this date",
    ),
    Doubt.CURRENCY_UNCONFIRMED: _names(
        "не удалось подтвердить, что текст действовал на эту дату",
        "мәтіннің осы күні қолданыста болғанын растау мүмкін болмады",
        "it could not be confirmed that the text was in force on this date",
    ),
    Doubt.UNOFFICIAL_LANGUAGE: _names(
        "цитата взята из неофициального перевода",
        "дәйексөз бейресми аудармадан алынған",
        "the quote comes from an unofficial translation",
    ),
    Doubt.NOT_CHECKED: _names("утверждение не проверялось", "тұжырым тексерілген жоқ", "it was not checked"),
    Doubt.CHECK_UNFINISHED: _names(
        "проверка смысла не завершилась",
        "мағынасын тексеру аяқталмады",
        "the check of its meaning did not finish",
    ),
    Doubt.PARTIAL_SUPPORT: _names(
        "закон подтверждает это только частично",
        "заң мұны ішінара ғана растайды",
        "the law supports it only in part",
    ),
    Doubt.CONFLICT: _names(
        "другое утверждение ему противоречит",
        "басқа тұжырым оған қайшы келеді",
        "another statement contradicts it",
    ),
    Doubt.BUILDS_ON_DOUBT: _names(
        "основано на неподтверждённом утверждении",
        "расталмаған тұжырымға негізделген",
        "it builds on a statement that is not confirmed",
    ),
}

RISKS: Mapping[RiskLevel, Names] = {
    RiskLevel.CRITICAL: _names("Критический риск", "Аса жоғары тәуекел", "Critical risk"),
    RiskLevel.HIGH: _names("Высокий риск", "Жоғары тәуекел", "High risk"),
    RiskLevel.MEDIUM: _names("Средний риск", "Орташа тәуекел", "Medium risk"),
    RiskLevel.LOW: _names("Низкий риск", "Төмен тәуекел", "Low risk"),
    RiskLevel.INFORMATIONAL: _names("К сведению", "Мәлімет үшін", "For information"),
}

CONFIDENCE: Mapping[Confidence, Names] = {
    Confidence.HIGH: _names("уверенность высокая", "сенімділік жоғары", "high confidence"),
    Confidence.MEDIUM: _names("уверенность средняя", "сенімділік орташа", "medium confidence"),
    Confidence.LOW: _names("уверенность низкая", "сенімділік төмен", "low confidence"),
}

FINDINGS: Mapping[FindingKind, Names] = {
    FindingKind.AMBIGUOUS: _names("Неясная формулировка", "Түсініксіз тұжырым", "Unclear wording"),
    FindingKind.POSSIBLY_UNFAIR: _names(
        "Возможно, невыгодное условие", "Тиімсіз болуы мүмкін шарт", "Possibly unfair term"
    ),
    FindingKind.CONFLICT_WITH_LAW: _names(
        "Возможное противоречие закону", "Заңға қайшы келуі мүмкін", "Possible conflict with the law"
    ),
    FindingKind.MISSING_PROVISION: _names(
        "Не хватает условия", "Шартта жетіспейтін талап", "Missing provision"
    ),
}

SECTIONS: Mapping[SectionKind, Names] = {
    SectionKind.NOTICE: _names("Важно", "Маңызды", "Please note"),
    SectionKind.ANSWER: _names("Краткий ответ", "Қысқаша жауап", "Short answer"),
    SectionKind.REMARKS: _names(
        "Что заметила программа", "Бағдарлама нені байқады", "What the program noticed"
    ),
    SectionKind.APPLICABLE_LAW: _names("Что говорит закон", "Заң не дейді", "What the law says"),
    SectionKind.ANALYSIS: _names("Анализ", "Талдау", "Analysis"),
    SectionKind.RISKS: _names("Риски", "Тәуекелдер", "Risks"),
    SectionKind.SOURCES: _names("Найденные статьи", "Табылған баптар", "Articles found"),
    SectionKind.LIMITATIONS: _names("Что остаётся неясным", "Не белгісіз қалды", "What remains uncertain"),
    SectionKind.LAWYER_REVIEW: _names(
        "Что показать юристу", "Заңгерге не көрсету керек", "What to show a lawyer"
    ),
}

_CURRENCY: Mapping[CurrencyReason, Names] = {
    CurrencyReason.CONFIRMED: _names(
        "Действовала на эту дату: редакция от {day}, статус сверен с источником.",
        "Осы күні қолданыста болған: {day} күнгі редакция, мәртебесі дереккөзбен салыстырылды.",
        "In force on this date: edition of {day}, status checked against the source.",
    ),
    CurrencyReason.EDITION_TOO_NEW: _names(
        "Эта редакция ({day}) новее выбранной даты. Более ранней у нас нет.",
        "Бұл редакция ({day}) таңдалған күннен кейін шыққан. Бізде одан ертерегі жоқ.",
        "This edition ({day}) is newer than the chosen date. We have no earlier one.",
    ),
    CurrencyReason.START_UNKNOWN: _names(
        "Не установлено, с какого дня акт начал действовать.",
        "Актінің қай күннен бастап қолданыла бастағаны анықталмаған.",
        "It is not established when the act started to apply.",
    ),
    CurrencyReason.NOT_STARTED: _names(
        "Акт действует только с {day}.",
        "Акт тек {day} күнінен бастап қолданылады.",
        "The act applies only from {day}.",
    ),
    CurrencyReason.STATUS_UNKNOWN: _names(
        "Источник не указал понятного нам статуса.",
        "Дереккөз бізге түсінікті мәртебені көрсетпеген.",
        "The source gives no status that we recognise.",
    ),
    CurrencyReason.ENDED: _names(
        "Акт утратил силу ({day}).",
        "Актінің күші жойылған ({day}).",
        "The act is no longer in force ({day}).",
    ),
    CurrencyReason.LATER_EDITION: _names(
        "Есть более поздняя редакция ({day}), которой у нас нет.",
        "Бізде жоқ кейінірек редакция бар ({day}).",
        "There is a later edition ({day}) that we do not have.",
    ),
    CurrencyReason.SOURCE_CHANGED: _names(
        "Источник изменил свой текст, и мы не смогли это учесть. У нас редакция от {day}.",
        "Дереккөз өз мәтінін өзгертті, біз оны ескере алмадық. Бізде {day} күнгі редакция бар.",
        "The source has changed its text, and we could not take that over. Our edition is of {day}.",
    ),
    CurrencyReason.TWO_WORDINGS: _names(
        "На одну дату в источнике есть два текста этой статьи, и они расходятся: в двух записях или на двух "
        "языках.",
        "Дереккөзде осы баптың бір күнгі екі мәтіні бір-біріне сәйкес келмейді: екі жазбада немесе екі "
        "тілде.",
        "For one date the source has two texts of this article that do not agree, in two records or in two "
        "languages.",
    ),
    CurrencyReason.APPLIES_LATER: _names(
        "Эта редакция статьи действует только с {day}.",
        "Баптың бұл редакциясы тек {day} күнінен бастап қолданылады.",
        "This wording applies only from {day}.",
    ),
    CurrencyReason.CONDITION: _names(
        "Источник указывает особое условие: {note}",
        "Дереккөз ерекше шартты көрсетеді: {note}",
        "The source attaches a condition: {note}",
    ),
    CurrencyReason.CHANGE_MISSING: _names(
        "Здесь нет изменения, которое действует с {day}.",
        "Мұнда {day} күнінен бастап қолданылатын өзгеріс жоқ.",
        "A change in force since {day} is missing here.",
    ),
    CurrencyReason.NOT_CHECKED: _names(
        "Источник последний раз проверялся {day}.",
        "Дереккөз соңғы рет {day} күні тексерілді.",
        "The source was last checked on {day}.",
    ),
}

_NO_DATE = _names("дата не указана", "күні көрсетілмеген", "date not given")


def about_currency(check: CurrencyCheck, language: Language) -> str:
    day = f"{check.day:%d.%m.%Y}" if check.day else _NO_DATE[language]
    return _CURRENCY[check.why][language].format(day=day, note=check.note)


TABLES: tuple[Mapping[StrEnum, Names], ...] = (  # type: ignore[assignment]
    HEADINGS,
    STATUSES,
    DOUBTS,
    RISKS,
    CONFIDENCE,
    FINDINGS,
    SECTIONS,
    _CURRENCY,
)


def clause_name(clause: Clause, language: Language) -> str:
    """How a reader finds a clause: by its printed number, or by its place if it has none."""
    place = clause.clause_id.removeprefix("k")
    number = clause.number or HEADINGS[Heading.FRAGMENT][language].format(number=place)
    return f"{clause.part}, {number}" if clause.part else number
