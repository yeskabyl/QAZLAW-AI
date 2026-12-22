"""The report as a Markdown file.

Most of the text was written by a model that had read untrusted documents. So every character with a meaning
in Markdown is escaped: a report must not be able to load a picture or show a link of somebody else.
"""

import re

from app.orchestration.labels import HEADINGS, Heading
from app.orchestration.view import FindingView, ReportView, SourceView, StatementView
from app.schemas.base import KAZAKHSTAN

_SPECIAL = re.compile(r"([\\`*_{}\[\]<>#|!~])")
_LIST_OR_RULE = re.compile(r"^(\s*)([-+=]|\d+[.)])(?=\s|[-=]|$)", re.MULTILINE)


def escaped(text: str) -> str:
    """Plain text that Markdown shows as it is."""
    marked = _SPECIAL.sub(r"\\\1", text)
    return _LIST_OR_RULE.sub(lambda found: f"{found[1]}{_shielded(found[2])}", marked)


def _shielded(marker: str) -> str:
    return f"{marker[:-1]}\\{marker[-1]}"  # "1." becomes "1\.", "-" becomes "\-"


def _lines(text: str) -> str:
    return escaped(text).replace("\n", "  \n")


def as_markdown(view: ReportView) -> str:
    def head(name: Heading) -> str:
        return HEADINGS[name][view.language]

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
        parts += [_finding(item, clauses, for_a_lawyer) for item in view.findings]
    if view.statements:
        parts.append(f"## {head(Heading.STATEMENTS)}")
        parts += [_statement(item) for item in view.statements]
    if view.sources:
        parts.append(f"## {head(Heading.SOURCES)}")
        parts += [_source(item, head(Heading.ARTICLE), head(Heading.EDITION)) for item in view.sources]
    parts.append(f"## {head(Heading.LIMITS)}")
    parts.append("\n".join(f"- {escaped(item)}" for item in view.limitations))
    return "\n\n".join(parts) + "\n"


def _finding(item: FindingView, clauses: str, for_a_lawyer: str) -> str:
    level = f"{item.risk.label}, {item.risk.confidence_label}" if item.risk else item.kind_label
    lines = [f"### {escaped(item.title)}", f"**{level}** · {item.kind_label} · *{item.label}*"]
    if item.clauses:
        lines.append(f"{clauses}: {escaped(', '.join(item.clauses))}")
    lines.append(_lines(item.explanation))
    if item.risk:
        lines.append(_lines(item.risk.consequence))
        if item.risk.lawyer_question:
            lines.append(f"**{for_a_lawyer}:** {_lines(item.risk.lawyer_question)}")
    return "\n\n".join(lines)


def _statement(item: StatementView) -> str:
    doubts = f": {escaped('; '.join(item.doubts))}" if item.doubts else ""
    lines = [f"- {_lines(item.text)}  \n  *{item.label}{doubts}*"]
    if item.checker_note:
        lines.append(f"  {_lines(item.checker_note)}")
    lines += [f"  > {escaped(quote.text)} \\[{quote.source}\\]" for quote in item.quotes]
    return "\n\n".join(lines)


def _source(item: SourceView, article: str, edition: str) -> str:
    title = f" {escaped(item.title)}." if item.title else ""
    return (
        f"\\[{item.number}\\] «{escaped(item.act)}», {article.format(number=item.article)}.{title} "
        f"{edition.format(day=f'{item.edition_date:%d.%m.%Y}')}  \n"
        f"{escaped(item.currency_note)}  \n<{item.url}>"
    )
