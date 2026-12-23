"""What a measurement says, on what kind of data, and whether it reaches its target."""

from collections.abc import Iterable
from enum import StrEnum
from typing import Self

from pydantic import Field, NonNegativeInt, model_validator

from app.schemas.base import NonEmpty, Schema


class Origin(StrEnum):
    """Where the test data comes from. Numbers on invented data say nothing about real contracts."""

    LAW = "drawn from the imported legislation by code"
    AI = "written by an AI assistant, not reviewed by a lawyer"
    INVENTED = "invented for the test"
    SOURCE = "read from the official site during the measurement"


class Result(Schema):
    metric: NonEmpty  # one of the ten in the specification
    what: NonEmpty  # what was counted
    origin: Origin
    count: NonNegativeInt = 0
    share: float | None = Field(default=None, ge=0, le=1)
    target: float | None = Field(default=None, ge=0, le=1)
    needs: str | None = None  # why there is no number

    @model_validator(mode="after")
    def _has_a_number_or_a_reason(self) -> Self:
        if (self.share is None) == (self.needs is None):
            raise ValueError("a result has either a number or a reason why there is none")
        return self

    @property
    def verdict(self) -> str:
        if self.share is None:
            return "not measured"
        if self.target is None:
            return "no target"
        return "reached" if self.share >= self.target else "MISSED"


def share_of(hits: Iterable[bool]) -> tuple[int, float | None]:
    counted = list(hits)
    return len(counted), sum(counted) / len(counted) if counted else None


def as_table(results: Iterable[Result]) -> str:
    """Markdown, for the terminal and for the documentation."""
    lines = [
        "| Metric | What was counted | Result | Cases | Target | Verdict | Data |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in results:
        value = f"{item.share:.1%}" if item.share is not None else f"needs {item.needs}"
        target = f"{item.target:.0%}" if item.target is not None else "–"
        lines.append(
            f"| {item.metric} | {item.what} | {value} | {item.count or '–'} | {target} | {item.verdict} "
            f"| {item.origin} |"
        )
    return "\n".join(lines)
