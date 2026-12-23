"""Building the report that a user receives. Everything here is code.

The Legal Writer supplies a text, and it is published only if the final gate accepts it. Otherwise the
checked claims are listed as they are. If no claim survived, the reader gets the articles that were found.
The limitations are added in every case.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from textwrap import shorten
from typing import Literal

from app.agents.base import evidence_for
from app.orchestration.labels import clause_name
from app.orchestration.phrases import Phrase, name_of_work, reason, say
from app.ports import CoveredAct
from app.schemas.base import AgentId, Language
from app.schemas.claims import StatementStatus
from app.schemas.contract import Clause, ParsedContract, ParseWarning
from app.schemas.legal import Evidence, SearchHit
from app.schemas.report import (
    ChangedArticle,
    Report,
    ReportBasis,
    ReportBlock,
    ReportSection,
    SectionKind,
    block_problems,
    report_problems,
)
from app.schemas.run import Outcome
from app.schemas.state import UNPLANNED_STEPS, StepFinished, TaskState

_SHOWN_CHARS = 700  # of an article in the list of sources; the page can open the whole text
_SHOWN_OF_A_CLAUSE = 200
_SOURCES_SHOWN = 8
_NUMBER_WITHOUT_TEXT = re.compile(r"\s*\n\s*\d+(-\d+)?[.)]$")  # of a paragraph that was cut off


@dataclass(frozen=True)
class Draft:
    """A report before the limitations are added."""

    author: Literal["writer", "code"]
    sections: tuple[ReportSection, ...]
    notes: tuple[str, ...] = ()  # what went wrong on the way


def choose_text(state: TaskState, written: Sequence[ReportSection]) -> Draft:
    """The writer's text if the gate accepts it, or else the plain list."""
    basis = ReportBasis.of(state)
    if written and not report_problems(written, basis):
        return Draft("writer", tuple(written))
    return plain_text(state, basis)


def plain_text(state: TaskState, basis: ReportBasis) -> Draft:
    """The checked claims as a list. The gate looks at every line of it, too."""
    language = state.request.reply_language
    by_status: dict[StatementStatus, list[ReportBlock]] = {status: [] for status in StatementStatus}
    for key, claim in state.claims.items():
        by_status[basis.claims[key]].append(ReportBlock(text=claim.text, claim_ids=(key,)))
    risks = [
        ReportBlock(text=item.in_words, finding_ids=(key,), claim_ids=item.claim_ids)
        for key, item in state.findings.items()
        if basis.findings[key] is not StatementStatus.REJECTED
    ]
    open_ends = [
        *by_status[StatementStatus.UNCONFIRMED],
        *by_status[StatementStatus.ASSUMPTION],
        *by_status[StatementStatus.MISSING_INFORMATION],
    ]
    wanted = (
        (SectionKind.ANSWER, by_status[StatementStatus.INTERPRETATION]),
        (SectionKind.APPLICABLE_LAW, by_status[StatementStatus.VERIFIED_FACT]),
        (SectionKind.RISKS, risks),
        (SectionKind.LIMITATIONS, open_ends),
    )
    blocked = 0
    sections = []
    for kind, blocks in wanted:
        good = tuple(block for block in blocks if not any(block_problems(kind, block, basis)))
        blocked += len(blocks) - len(good)
        if good:
            sections.append(ReportSection(kind=kind, blocks=good))
    notes = (say(Phrase.BLOCKED, language, count=blocked),) if blocked else ()
    if not sections:
        return sources_text(state, Phrase.NOTHING_CONFIRMED, notes=notes)
    return Draft("code", (_notice(say(Phrase.PLAIN, language)), *sections), notes)


@dataclass(frozen=True)
class Found:
    """What the search found for one clause of a contract, or for the request itself."""

    clause: Clause | None
    hits: Sequence[SearchHit]


def sources_text(
    state: TaskState, why: Phrase, found: Sequence[Found] = (), notes: tuple[str, ...] = ()
) -> Draft:
    """Only the articles that were found: those in ``found``, or else those the task knows already."""
    language = state.request.reply_language
    if not any(item.hits for item in found):
        found = [Found(None, [SearchHit(evidence=item) for item in _most_relevant(state)])]
    blocks = tuple(block for item in found for block in _blocks(item, language))
    if not blocks:
        notices = (_notice(say(why, language)), _notice(say(Phrase.NOTHING_FOUND, language)))
        return Draft("code", notices, notes)
    sources = ReportSection(kind=SectionKind.SOURCES, blocks=blocks)
    return Draft("code", (_notice(say(why, language)), sources), notes)


def _blocks(found: Found, language: Language) -> list[ReportBlock]:
    clause = found.clause
    if clause is None:
        return [
            ReportBlock(text=_beginning(hit), evidence_ids=(hit.evidence.evidence_id,)) for hit in found.hits
        ]
    begins = shorten(clause.text, _SHOWN_OF_A_CLAUSE, placeholder=" …")
    return [
        ReportBlock(
            text=say(Phrase.CLAUSE, language, name=clause_name(clause, language), text=begins),
            evidence_ids=tuple(hit.evidence.evidence_id for hit in found.hits),
            clause_ids=(clause.clause_id,),
        )
    ]


def notice_text(text: str) -> Draft:
    return Draft("code", (_notice(text),))


def finish(
    state: TaskState,
    draft: Draft,
    acts: Sequence[CoveredAct],
    now: datetime,
    contract: ParsedContract | None = None,
    changed: tuple[ChangedArticle, ...] = (),
    ai_generated: bool = True,
    remarks: ReportSection | None = None,
) -> Report:
    """Add what code noticed, and what the reader has to know about the limits of this report."""
    sections = draft.sections
    if contract is not None and state.plan is not None and not _has_findings(state):
        sections = _with_notice(sections, say(Phrase.NO_FINDINGS, state.request.reply_language))
    return Report(
        task_id=state.task_id,
        language=state.request.reply_language,
        as_of=state.request.as_of,
        created_at=now,
        author=draft.author,
        sections=_with_remarks(sections, remarks),
        limitations=(*draft.notes, *limitations(state, acts, contract, changed)),
        changed=changed,
        ai_generated=ai_generated,
    )


def _has_findings(state: TaskState) -> bool:
    return any(item is not StatementStatus.REJECTED for item in ReportBasis.of(state).findings.values())


def _with_notice(sections: tuple[ReportSection, ...], text: str) -> tuple[ReportSection, ...]:
    """At the top. An all-clear is the most dangerous answer, because nobody looks a second time."""
    if sections and sections[0].kind is SectionKind.NOTICE:
        first = sections[0].model_copy(update={"blocks": (*sections[0].blocks, *_notice(text).blocks)})
        return (first, *sections[1:])
    return (_notice(text), *sections)


def _with_remarks(
    sections: tuple[ReportSection, ...], remarks: ReportSection | None
) -> tuple[ReportSection, ...]:
    """Right after the answer, or after the notice that there is none."""
    if remarks is None:
        return sections
    first = [section.kind in (SectionKind.NOTICE, SectionKind.ANSWER) for section in sections]
    place = first.index(False) if False in first else len(sections)
    return (*sections[:place], remarks, *sections[place:])


def limitations(
    state: TaskState,
    acts: Sequence[CoveredAct],
    contract: ParsedContract | None = None,
    changed: Iterable[ChangedArticle] = (),
) -> tuple[str, ...]:
    language = state.request.reply_language
    clauses = contract.clauses if contract else ()
    found = [
        say(
            Phrase.UNFINISHED,
            language,
            what=name_of_work(agent, language),
            why=reason(step.failure, language),
        )
        for agent, step in unfinished_steps(state)
    ]
    if numbers := _names_of_clauses(state.unreviewed_clauses, clauses, language):
        found.append(say(Phrase.UNREVIEWED, language, items=numbers))
    if state.findings and not state.evidence:
        found.append(say(Phrase.NOTHING_FOUND, language))
    if state.parse_warnings:
        found.append(say(Phrase.PARSING, language, items=_warnings(state.parse_warnings, language)))
    as_of = f"{state.request.as_of:%d.%m.%Y}"
    if contract and contract.dated and contract.dated != state.request.as_of:
        found.append(say(Phrase.OTHER_DATE, language, date=f"{contract.dated:%d.%m.%Y}", as_of=as_of))
    if items := "; ".join(_changed_article(item, state, language) for item in changed):
        found.append(say(Phrase.CHANGED, language, date=as_of, items=items))
    if left_out := _left_out(state):
        found.append(say(Phrase.LEFT_OUT, language, items=left_out))
    found.append(say(Phrase.AS_OF, language, date=as_of))
    if acts:
        titles = "; ".join(f"«{act.title}»" for act in acts)
        found.append(say(Phrase.COVERAGE, language, titles=titles))
    if not language.quotable:
        found.append(say(Phrase.TRANSLATION, language))
    return (*found, say(Phrase.NOT_OFFICIAL, language), say(Phrase.NOT_ADVICE, language))


def unfinished_steps(state: TaskState) -> list[tuple[AgentId, StepFinished]]:
    """Steps whose last run did not complete. An earlier failure that was made good does not count."""
    agents = {step.step_id: step.agent for step in state.plan.steps} if state.plan else {}
    agents |= UNPLANNED_STEPS
    last: dict[str, StepFinished] = {}
    for (step_id, _), step in sorted(state.finished.items(), key=lambda item: item[0][1]):
        last[step_id] = step
    failed = [(agents[key], step) for key, step in last.items() if step.outcome is not Outcome.COMPLETED]
    # Several steps of one agent that failed for one reason are one message.
    return list({(agent, step.failure): (agent, step) for agent, step in failed}.values())


def _left_out(state: TaskState) -> str:
    """Articles that a specialist did not get to read because they were too long together."""
    missing: dict[str, None] = {}
    for step in state.plan.steps if state.plan else ():
        if step.agent in (AgentId.LEGAL_ANALYST, AgentId.COMPLIANCE):
            missing |= dict.fromkeys(evidence_for(state, step)[1])
    return "; ".join(f"{state.evidence[key].act_title}, {state.evidence[key].article}" for key in missing)


def _names_of_clauses(ids: Iterable[str], clauses: Sequence[Clause], language: Language) -> str:
    names = {clause.clause_id: clause_name(clause, language) for clause in clauses}
    return ", ".join(names.get(clause_id, clause_id) for clause_id in ids)


def _changed_article(item: ChangedArticle, state: TaskState, language: Language) -> str:
    old = state.evidence[item.evidence_id]
    if item.edition_date is None:
        return say(Phrase.GONE_ARTICLE, language, act=old.act_title, article=old.article)
    day = f"{item.edition_date:%d.%m.%Y}"
    return say(Phrase.CHANGED_ARTICLE, language, act=old.act_title, article=old.article, date=day)


_WARNINGS = {
    ParseWarning.NO_TEXT_LAYER: {
        Language.RU: "есть страницы без текста, например сканы",
        Language.KZ: "мәтіні жоқ беттер бар, мысалы сканерленген",
        Language.EN: "there are pages without text, for example scans",
    },
    ParseWarning.NUMBERING_GAP: {
        Language.RU: "в нумерации пунктов есть пропуск",
        Language.KZ: "тармақтардың нөмірленуінде үзіліс бар",
        Language.EN: "a number is missing between the clauses",
    },
    ParseWarning.NO_NUMBERS: {
        Language.RU: "пункты не пронумерованы, поэтому текст разделён по абзацам",
        Language.KZ: "тармақтар нөмірленбеген, сондықтан мәтін абзацтар бойынша бөлінді",
        Language.EN: "the clauses have no numbers, so the text was split by paragraphs",
    },
    ParseWarning.RECOGNISED_TEXT: {
        Language.RU: "текст распознан по скану до нас и может содержать ошибки, сверьте его с оригиналом",
        Language.KZ: "мәтін бұған дейін сканнан танылған, онда қате болуы мүмкін, түпнұсқамен салыстырыңыз",
        Language.EN: "the text comes from a scan and may contain mistakes, compare it with the original",
    },
    ParseWarning.HIDDEN_TEXT: {
        Language.RU: "в файле есть невидимый текст (белый, очень мелкий или скрытый); он тоже прочитан",
        Language.KZ: "файлда көрінбейтін мәтін бар (ақ, өте ұсақ немесе жасырын); ол да оқылды",
        Language.EN: "the file has text that nobody sees (white, tiny or hidden); it was read as well",
    },
    ParseWarning.TRACKED_CHANGES: {
        Language.RU: "в файле есть непринятые исправления; текст прочитан так, как будто все они приняты",
        Language.KZ: "файлда қабылданбаған түзетулер бар; мәтін олардың бәрі қабылданғандай оқылды",
        Language.EN: "the file has tracked changes; it was read as if all of them were accepted",
    },
    ParseWarning.PARTS_NOT_READ: {
        Language.RU: "в файл вложены части другого формата, они не прочитаны",
        Language.KZ: "файлға басқа пішімдегі бөліктер салынған, олар оқылмады",
        Language.EN: "the file contains parts in another format, they were not read",
    },
}


def _warnings(warnings: Iterable[ParseWarning], language: Language) -> str:
    return "; ".join(_WARNINGS[warning][language] for warning in dict.fromkeys(warnings))


def _most_relevant(state: TaskState) -> list[Evidence]:
    """The articles that the researcher named first for each issue, then the others in order of finding."""
    named = [key for issue in state.issues.values() for key in issue.evidence_ids]
    ordered = dict.fromkeys([*named, *state.evidence])
    return [state.evidence[key] for key in ordered][:_SOURCES_SHOWN]


def _notice(text: str) -> ReportSection:
    return ReportSection(kind=SectionKind.NOTICE, blocks=(ReportBlock(text=text),))


def _beginning(hit: SearchHit) -> str:
    """The part that matched, or the beginning of the article, cut after a sentence or a word."""
    text = hit.passage or hit.evidence.text
    if len(text) <= _SHOWN_CHARS:
        return text
    cut = text[:_SHOWN_CHARS]
    ends = [found.end() for found in re.finditer(r"[.;](?=\s)", cut)]
    whole = cut[: ends[-1]] if ends and ends[-1] > _SHOWN_CHARS // 2 else cut.rsplit(None, 1)[0]
    return f"{_NUMBER_WITHOUT_TEXT.sub('', whole)} …"
