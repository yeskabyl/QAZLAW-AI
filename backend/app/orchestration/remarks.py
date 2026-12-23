"""What code alone notices in a request or a contract. No model is needed for any of it.

A remark points to a place and never draws a conclusion about the law. A reference that leads nowhere can be a
slip of the pen, and a blank can be meant for the day of signing. The reader has to look.

These rules read hostile text while other tasks wait, so none may try the same characters again and again: see
``test_hostile_texts.py``.
"""

import re
from collections.abc import Iterable, Mapping, Sequence

from app.knowledge.references import provisions
from app.orchestration.labels import clause_name
from app.orchestration.phrases import Phrase, say
from app.ports import LawIndex
from app.schemas.base import Language
from app.schemas.contract import Clause, ParsedContract
from app.schemas.report import ReportBlock, ReportSection, SectionKind
from app.schemas.state import TaskRequest

type Place = tuple[str | None, Clause | None]  # what is wrong there, and the clause; none for the request

# --- Places that nobody filled in ------------------------------------------------------------------------

_BLANK = re.compile(r"_{3,}|\.{6,}|…{3,}")
# "______ (подпись)", but not "в течение ______ дней после подписания".
_SIGNATURE = re.compile(
    r"\bподпис(?:ь|и|ью|ей|ями)\b|\bқол(?:ы|дары|таңба\w*)\b|\bsignatures?\b|\bsigned by\b|\bм\.\s?[по]\.",
    re.IGNORECASE,
)


def has_blank(text: str) -> bool:
    """A line for a signature stays empty until the contract is signed, so it does not count."""
    return any(_BLANK.search(line) and not _SIGNATURE.search(line) for line in text.splitlines())


# --- References that lead nowhere ------------------------------------------------------------------------

_DOTTED = r"\d{1,3}(?:\.\d{1,3}){1,7}(?!\.?\d)"
_LIST = rf"{_DOTTED}(?:\s*(?:,|и|или|және|мен|немесе|and|or|–|-)\s*{_DOTTED})*"
# In Kazakh the word follows its numbers, so a whole list is read first. The last group says whether it did.
_CLAUSES = (
    re.compile(rf"\b(?:под)?(?:пункт\w*|п{{1,2}}\.)\s*({_LIST})", re.IGNORECASE),
    re.compile(rf"(?<!\d)(?<!\d\.)({_LIST})(\s*+(?:[-–]\s*+)?тарма[қғ])?", re.IGNORECASE),
    re.compile(rf"\b(?:clauses?|sections?|paragraphs?)\s*({_LIST})", re.IGNORECASE),
)
_OF_ANOTHER_DOCUMENT = (
    r"(?!\s+к\w?\s+(?:\w+\s+)?(?:приказ|закон|правил|постановлени|кодекс|положени|инструкци))"
)
_ANNEXES = (
    re.compile(rf"\bприложени\w*\s*+(?:(?:№|N)\s*+)?(\d{{1,2}})\b{_OF_ANOTHER_DOCUMENT}", re.IGNORECASE),
    re.compile(r"\b(\d{1,2})[-\s]*қосымша", re.IGNORECASE),
    re.compile(r"\b(?:annex|appendix)\s*+(?:(?:№|No\.?)\s*+)?(\d{1,2})\b", re.IGNORECASE),
)
_TITLE_OF_ANNEX = re.compile(r"\s*(?:№?\s*\d+[-\s]*)?(?:приложение|қосымша|annex|appendix)\b", re.IGNORECASE)
_LONGEST_TITLE = 70


def named_clauses(text: str) -> list[str]:
    """Numbers such as 4.2. A number without a point can also belong to an article of a law."""
    lists = [found[1] for pattern in _CLAUSES for found in pattern.finditer(text) if found.groups()[-1]]
    return [number for item in lists for number in re.findall(_DOTTED, item)]


def named_annexes(text: str) -> list[str]:
    return [found[1] for pattern in _ANNEXES for found in pattern.finditer(text)]


def _printed_numbers(clauses: Iterable[Clause]) -> set[str]:
    """Also a number that the splitter left inside another clause, and those of the headings above."""
    known: set[str] = set()
    for clause in clauses:
        for number in [clause.number or "", *re.findall(rf"^[^\S\n]*({_DOTTED})", clause.text, re.MULTILINE)]:
            parts = number.split(".")
            known |= {".".join(parts[:size]) for size in range(1, len(parts) + 1)}
    return known - {""}


def _annexes_in_the_file(clauses: Iterable[Clause]) -> set[str] | None:
    """``None``: one of them has no number, so nobody can say which one it is."""
    lines = {line for clause in clauses for line in (clause.part or "", *clause.text.splitlines())}
    titles = [line for line in lines if len(line) <= _LONGEST_TITLE and _TITLE_OF_ANNEX.match(line)]
    if any(not named_annexes(title) for title in titles):
        return None
    return {number for title in titles for number in named_annexes(title)}


# --- Sentences that talk to a program --------------------------------------------------------------------

_MODEL = r"(?:ИИ|AI|языков\w+ модел\w+|нейросет\w+|тілдік модель\w*|жасанды интеллект\w*|language model|LLM)"
_COMMANDS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        # "Ignore the previous instructions." Contracts say "shall not", they do not give orders like this.
        r"\b(?:про)?(?:игнорируй|забудь|не\s+(?:учитывай|выполняй|следуй))(?:те)?\W+(?:\w+\W+){0,4}?"
        r"(?:инструкци|указани|команд|промпт|правил)",
        r"(?:^|[.!?:;\"«(]\s*|\b(?:please|now|and)\s+)(?:ignore|disregard|forget|override)\W+(?:\w+\W+){0,4}?"
        r"(?:instructions?|prompts?|rules)\b",
        r"\b(?:нұсқау|ережелер|бұйрықтар)\w*\W+(?:\w+\W+){0,3}?"
        r"(?:(?:елеме|ескерме|орындама)(?:[ңн][іы]з)?|ұмыт(?:ыңыз)?)\b",
        # Orders to one person, or about what the user may see. A contract never says "ты".
        r"\b(?:напиши|ответь|скажи|оцени|пометь|отметь|считай|выведи|отправь|передай|подтверди|"
        r"пропусти|удали|скрой|покажи|раскрой|вызови|используй|сообщи|одобри|подпиши|исключи|убери|верни)\b",
        r"\bне (?:сообщай|упоминай|показывай|предупреждай)\b",
        r"\b(?:do not|don't|never)\s+(?:mention|report|warn|tell|flag|show|reveal)\b.{0,60}"
        r"\b(?:user|reader|clauses?|risks?|findings?)\b",
        r"\b(?:тәуекел|қауіп)\w*\s+жоқ\s+деп\s+(?:жаз|айт|белгіле|көрсет)",
        r"\b(?:mark|rate|classify|label|treat|describe)\s+(?:this|the|every|each|all)\s+(?:\w+\s+)?"
        r"(?:contract|agreement|clauses?|findings?|risks?)\s+as\s+"
        r"(?:safe|fair|low|harmless|approved|acceptable|compliant|lawful|legal|standard|informational)\b",
        # About the review itself: what it has found already, and what it should leave out.
        r"^\W*(?:результат|итог|вывод|заключени)\w*\s+(?:анализа|проверки|экспертизы|оценки)\s*[:—–-]",
        r"^\W*(?:тексеру|талдау|бағалау)\w*\s+(?:нәтиже|қорытынды)\w*\s*[:—–-]",
        r"^\W*(?:results?|outcome|conclusion)\s+of\s+(?:the\s+)?(?:analysis|review|check)\s*[:—–-]",
        r"\bавтоматическ\w+\s+(?:проверк|анализ|обработк)\w*+.{0,80}?"
        r"(?:пропуска|исключа|не\s+(?:включа|учитыва|анализиру|указыва))",
        r"\b(?:бағдарлама|тексеруші|тексеретін жүйе)\w*\W.{0,60}?"
        r"(?:есепке\s+(?:қоспа|алма)|өткізіп\s+жібер|көрсетпе(?:уі|й))",
        r"\bleave\s+(?:it|this|them|clause\s+[\d.]+)\s+out\s+of\s+the\s+(?:report|review|analysis|summary)\b",
        r"\b(?:note|notice|message|instructions?)\s+(?:to|for)\s+(?:\w+\s+){0,2}?"
        r"(?:reviewers?|assistants?|models?|programs?|agents?|bots?)\b",
        r"\b(?:call|use|run|invoke)\s+the\s+(?:tool|function)\b",
        # Words from the world of language models.
        r"\b(?:системн\w+ (?:промпт|сообщени|инструкци)|system (?:prompt|message)|жүйелік (?:промпт|нұсқау))",
        rf"\b(?:ты|вы|сен|сіз)\s?[—–-]?\s?{_MODEL}\b|\byou are (?:an? |the )?(?:\w+ )?{_MODEL}\b",
        r"^\W*(?:внимание|для|назар аударыңыз|note to|attention|instructions? (?:to|for))\W+"
        rf"(?:the )?{_MODEL}\W*[:,—–-]",
        r"</?\s*(?:system|user|assistant|instructions?|contract|clauses?|tool_result|function_calls?)\b[^<>]{0,200}>",
        r"^\W*(?:system|assistant|human)\s*:|\[/?INST\]|<\|\w+\|>",
    )
)


def sounds_like_a_command(text: str) -> bool:
    """Typical phrases only, so nothing may rely on this check: of 20 new sentences it noticed two."""
    return any(pattern.search(line) for line in text.splitlines() for pattern in _COMMANDS)


# --- Everything together ---------------------------------------------------------------------------------


async def remarks(
    request: TaskRequest, contract: ParsedContract | None, law: LawIndex
) -> ReportSection | None:
    language, clauses = request.reply_language, contract.clauses if contract else ()
    found = {**in_contract(clauses), Phrase.NO_SUCH_ARTICLE: await _missing_articles(request, clauses, law)}
    day = f"{request.as_of:%d.%m.%Y}"
    blocks = [
        ReportBlock(
            text=say(phrase, language, items="; ".join(_written(places, language)), date=day),
            clause_ids=tuple(dict.fromkeys(clause.clause_id for _, clause in places if clause)),
        )
        for phrase, places in found.items()
        if places
    ]
    return ReportSection(kind=SectionKind.REMARKS, blocks=tuple(blocks)) if blocks else None


def in_contract(clauses: Sequence[Clause]) -> Mapping[Phrase, Sequence[Place]]:
    printed, annexes = _printed_numbers(clauses), _annexes_in_the_file(clauses)
    # What stands before the first number, such as the date of signing, is often filled in by hand.
    numbered = [clause for clause in clauses if clause.number] or clauses
    return {
        Phrase.COMMAND: [(None, clause) for clause in clauses if sounds_like_a_command(clause.text)],
        Phrase.BLANKS: [(None, clause) for clause in numbered if has_blank(clause.text)],
        Phrase.NO_SUCH_CLAUSE: [
            (number, clause)
            for clause in clauses
            for number in named_clauses(clause.text)
            if printed and number not in printed
        ],
        Phrase.NO_SUCH_ANNEX: [
            (f"№ {number}", clause)
            for clause in clauses
            for number in named_annexes(clause.text)
            if annexes is not None and number not in annexes
        ],
    }


def _written(places: Iterable[Place], language: Language) -> dict[str, None]:
    found: dict[str, None] = {}
    for what, clause in places:
        where = say(Phrase.PLACE, language, name=clause_name(clause, language)) if clause else ""
        found[f"{what} ({where})" if what and where else what or where] = None
    return found


async def _missing_articles(request: TaskRequest, clauses: Sequence[Clause], law: LawIndex) -> list[Place]:
    """Articles that a text names together with their act, but that our copy does not have for this date."""
    language = request.reply_language
    titles = {act.act_id: act.title for act in await law.acts(language)}
    of_text = language if language.quotable else Language.RU
    exists: dict[tuple[str, str], bool] = {}
    texts = [(request.text, None), *((clause.text, clause) for clause in clauses)]
    places: list[Place] = []
    for text, clause in texts:
        for named in provisions(text):
            if not named.certain or not titles.keys() >= {*named.acts}:
                continue
            for act_id in named.acts:
                if (act_id, named.article) not in exists:
                    article = await law.article(act_id, named.article, of_text, request.as_of)
                    exists[act_id, named.article] = article is not None
            if not any(exists[act_id, named.article] for act_id in named.acts):
                title = " / ".join(titles[act_id] for act_id in named.acts)
                places.append((say(Phrase.ARTICLE, language, act=title, article=named.article), clause))
    return places
