"""The report as a Markdown file.

Most of the text was written by a model that had read untrusted documents. So every character with a meaning
in Markdown is escaped: a report must not be able to load a picture or show a link of somebody else.
"""

import re
from collections.abc import Iterable
from textwrap import indent

from app.orchestration.labels import HEADINGS, Heading
from app.orchestration.view import ClauseView, FindingView, ReportView, SourceView, StatementView
from app.schemas.base import KAZAKHSTAN
from app.schemas.contract import Obligation

_SPECIAL = re.compile(r"([\\`*_{}\[\]<>#|!~])")
_LIST_OR_RULE = re.compile(r"^([^\S\n]*)([-+=]|\d+[.)])(?=\s|[-=]|$)", re.MULTILINE)


def escaped(text: str) -> str:
    """Plain text that Markdown shows as it is."""
    marked = _SPECIAL.sub(r"\\\1", text)
    return _LIST_OR_RULE.sub(lambda found: f"{found[1]}{_shielded(found[2])}", marked)


def _shielded(marker: str) -> str:
    return f"{marker[:-1]}\\{marker[-1]}"  # "1." becomes "1\.", "-" becomes "\-"


def _lines(text: str) -> str:
    return escaped(text).replace("\n", "  \n")


def _quoted(text: str) -> str:
    return "  \n".join(f"> {escaped(line)}" for line in text.splitlines())


def as_markdown(view: ReportView) -> str:
    def head(name: Heading) -> str:
        return HEADINGS[name][view.language]

    places = {item.claim_id: place for place, item in enumerate(view.statements, start=1)}

    def based_on(claim_ids: Iterable[str]) -> str:
        numbers = ", ".join(map(str, sorted(places[key] for key in claim_ids)))
        return head(Heading.BASED_ON).format(numbers=numbers) if numbers else ""

    parts = [
        f"# {head(Heading.REPORT)}",
        f"**{head(Heading.QUESTION)}:** {_lines(view.question)}",
        f"**{head(Heading.AS_OF)}:** {view.as_of:%d.%m.%Y}  \n"
        f"**{head(Heading.CREATED)}:** {view.created_at.astimezone(KAZAKHSTAN):%d.%m.%Y %H:%M} (UTC+5)",
    ]
    if view.ai_generated:
        parts.append(f"*{head(Heading.MADE_BY_AI)}*")
    for section in view.sections:
        parts.append(f"## {section.title}")
        for block in section.blocks:
            marks = "".join(f" \\[{number}\\]" for number in block.sources)
            label = f"  \n*{block.label}*" if block.label else ""
            parts.append(f"{_lines(block.text)}{marks}{label}")
    if view.findings:
        parts.append(f"## {head(Heading.FINDINGS)}")
        clauses, for_a_lawyer = head(Heading.CLAUSES), head(Heading.FOR_A_LAWYER)
        parts += [_finding(item, clauses, for_a_lawyer, based_on(item.claim_ids)) for item in view.findings]
    if view.clauses:
        parts.append(f"## {head(Heading.CONTRACT)}")
        not_reviewed, close = head(Heading.NOT_REVIEWED), head(Heading.CLOSE)
        parts += [_clause(item, not_reviewed, close) for item in view.clauses]
    if view.statements:
        parts.append(f"## {head(Heading.STATEMENTS)}")
        parts += [
            _statement(item, places[item.claim_id], based_on(item.builds_on)) for item in view.statements
        ]
    if view.sources:
        parts.append(f"## {head(Heading.SOURCES)}")
        words = (head(Heading.ARTICLE), head(Heading.EDITION), head(Heading.CHANGED))
        parts += [_source(item, *words) for item in view.sources]
    parts.append(f"## {head(Heading.LIMITS)}")
    parts.append("\n".join(f"- {escaped(item)}" for item in view.limitations))
    return "\n\n".join(parts) + "\n"


def _finding(item: FindingView, clauses: str, for_a_lawyer: str, based_on: str) -> str:
    level = f"{item.risk.label}, {item.risk.confidence_label}" if item.risk else item.kind_label
    lines = [f"### {escaped(item.title)}", f"**{level}** · {item.kind_label} · *{item.label}*"]
    if item.clauses:
        lines.append(f"{clauses}: {escaped(', '.join(item.clauses))}")
    lines.append(_lines(item.explanation))
    if based_on:
        lines.append(f"*{based_on}*")
    if item.risk:
        lines.append(_lines(item.risk.consequence))
        if item.risk.lawyer_question:
            lines.append(f"**{for_a_lawyer}:** {_lines(item.risk.lawyer_question)}")
    return "\n\n".join(lines)


def _clause(item: ClauseView, not_reviewed: str, close: str) -> str:
    heading = f". {escaped(item.heading)}" if item.heading else ""
    lines = [f"### {escaped(item.name)}{heading}"]
    lines.append(_quoted(item.text))
    lines.append(_lines(item.summary) if item.summary else f"*{not_reviewed}*")
    if item.sources:
        lines.append(f"{close}:{''.join(f' \\[{number}\\]' for number in item.sources)}")
    if item.obligations:
        lines.append("\n".join(f"- {_duty(duty)}" for duty in item.obligations))
    return "\n\n".join(lines)


def _duty(item: Obligation) -> str:
    deadline = f" ({escaped(item.deadline)})" if item.deadline else ""
    return f"{escaped(item.party)}: {escaped(item.duty)}{deadline}"


def _statement(item: StatementView, place: int, based_on: str) -> str:
    doubts = f": {escaped('; '.join(item.doubts))}" if item.doubts else ""
    lines = [f"{_lines(item.text)}  \n*{item.label}{doubts}*"]
    if item.checker_note:
        lines.append(_lines(item.checker_note))
    lines += [f"{_quoted(quote.text)} \\[{quote.source}\\]" for quote in item.quotes]
    if based_on:
        lines.append(f"*{based_on}*")
    mark = f"{place}. "
    return mark + indent("\n\n".join(lines), " " * len(mark)).lstrip()


def _source(item: SourceView, article: str, edition: str, changed: str) -> str:
    title = f" {escaped(item.title)}." if item.title else ""
    return (
        f"\\[{item.number}\\] «{escaped(item.act)}», {article.format(number=item.article)}.{title} "
        f"{edition.format(day=f'{item.edition_date:%d.%m.%Y}')}  \n"
        f"{escaped(item.currency_note)}{f' {changed}' if item.changed else ''}  \n<{item.url}>"
    )
