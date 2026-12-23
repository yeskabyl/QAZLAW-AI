"""How a contract looks when it leaves the platform."""

import re

from app.schemas.contract import ParsedContract

PLACEHOLDER = re.compile(r"\[[A-Z]+_\d{1,4}\]")  # stands for personal data that was hidden


def as_sent(contract: ParsedContract) -> str:
    """All text that the agents get from this contract, for the person who has to allow it."""
    parts = []
    part = heading = None
    for clause in contract.clauses:
        if clause.part and clause.part != part:
            parts.append(clause.part.upper())
        if clause.heading and clause.heading != heading:
            parts.append(clause.heading)
        part, heading = clause.part, clause.heading
        parts.append(f"{clause.number}. {clause.text}" if clause.number else clause.text)
    return "\n\n".join(parts)
