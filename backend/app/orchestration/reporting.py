"""Building the report that a user receives. Everything here is code.

The Legal Writer supplies a text, and it is published only if the final gate accepts it. Otherwise the
checked claims are listed as they are. If no claim survived, the reader gets the articles that were found.
The limitations are added in every case.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.agents.base import evidence_for
from app.orchestration.phrases import Phrase, name_of_work, reason, say
from app.ports import CoveredAct
from app.schemas.base import AgentId, Language
from app.schemas.claims import StatementStatus
from app.schemas.contract import Clause, ParseWarning
from app.schemas.legal import Evidence, SearchHit
from app.schemas.report import (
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
        ReportBlock(text=f"{item.title}. {item.explanation}", finding_ids=(key,), claim_ids=item.claim_ids)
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
    return Draft("code", (_notice(Phrase.PLAIN, language), *sections), notes)


def sources_text(
    state: TaskState, why: Phrase, hits: Sequence[SearchHit] = (), notes: tuple[str, ...] = ()
) -> Draft:
    """Only the articles that were found: those in ``hits``, or else those the task knows already."""
    language = state.request.reply_language
    found = list(hits) or [SearchHit(evidence=item) for item in _most_relevant(state)]
    if not found:
        return Draft("code", (_notice(why, language), _notice(Phrase.NOTHING_FOUND, language)), notes)
    blocks = tuple(
        ReportBlock(text=_beginning(hit), evidence_ids=(hit.evidence.evidence_id,)) for hit in found
    )
    return Draft(
        "code", (_notice(why, language), ReportSection(kind=SectionKind.SOURCES, blocks=blocks)), notes
    )


def notice_text(why: Phrase, language: Language) -> Draft:
    return Draft("code", (_notice(why, language),))


def finish(
    state: TaskState,
    draft: Draft,
    acts: Sequence[CoveredAct],
    now: datetime,
    clauses: Sequence[Clause] = (),
    ai_generated: bool = True,
) -> Report:
    """Add what the reader has to know about the limits of this report."""
    return Report(
        task_id=state.task_id,
        language=state.request.reply_language,
        as_of=state.request.as_of,
        created_at=now,
        author=draft.author,
        sections=draft.sections,
        limitations=(*draft.notes, *limitations(state, acts, clauses)),
        ai_generated=ai_generated,
    )


def limitations(state: TaskState, acts: Sequence[CoveredAct], clauses: Sequence[Clause]) -> tuple[str, ...]:
    language = state.request.reply_language
    found = [
        say(
            Phrase.UNFINISHED,
            language,
            what=name_of_work(agent, language),
            why=reason(step.failure, language),
        )
        for agent, step in unfinished_steps(state)
    ]
    if numbers := _names_of_clauses(state.unreviewed_clauses, clauses):
        found.append(say(Phrase.UNREVIEWED, language, items=numbers))
    if state.findings and not state.evidence:
        found.append(say(Phrase.NOTHING_FOUND, language))
    if state.parse_warnings:
        found.append(say(Phrase.PARSING, language, items=_warnings(state.parse_warnings, language)))
    if left_out := _left_out(state):
        found.append(say(Phrase.LEFT_OUT, language, items=left_out))
    found.append(say(Phrase.AS_OF, language, date=f"{state.request.as_of:%d.%m.%Y}"))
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


def _names_of_clauses(ids: Iterable[str], clauses: Sequence[Clause]) -> str:
    numbers = {clause.clause_id: clause.number or clause.clause_id for clause in clauses}
    return ", ".join(numbers.get(clause_id, clause_id) for clause_id in ids)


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
    ParseWarning.LANGUAGE_UNCLEAR: {
        Language.RU: "язык части текста не определён",
        Language.KZ: "мәтіннің бір бөлігінің тілі анықталмады",
        Language.EN: "the language of a part of the text is not clear",
    },
}


def _warnings(warnings: Iterable[ParseWarning], language: Language) -> str:
    return "; ".join(_WARNINGS[warning][language] for warning in dict.fromkeys(warnings))


def _most_relevant(state: TaskState) -> list[Evidence]:
    """The articles that the researcher named first for each issue, then the others in order of finding."""
    named = [key for issue in state.issues.values() for key in issue.evidence_ids]
    ordered = dict.fromkeys([*named, *state.evidence])
    return [state.evidence[key] for key in ordered][:_SOURCES_SHOWN]


def _notice(phrase: Phrase, language: Language) -> ReportSection:
    return ReportSection(kind=SectionKind.NOTICE, blocks=(ReportBlock(text=say(phrase, language)),))


def _beginning(hit: SearchHit) -> str:
    """The part that matched, or the beginning of the article, cut after a sentence or a word."""
    text = hit.passage or hit.evidence.text
    if len(text) <= _SHOWN_CHARS:
        return text
    cut = text[:_SHOWN_CHARS]
    ends = [found.end() for found in re.finditer(r"[.;](?=\s)", cut)]
    whole = cut[: ends[-1]] if ends and ends[-1] > _SHOWN_CHARS // 2 else cut.rsplit(None, 1)[0]
    return f"{_NUMBER_WITHOUT_TEXT.sub('', whole)} …"
