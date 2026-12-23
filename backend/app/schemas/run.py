"""What a run may spend, what it has spent, and the ways in which it can fail."""

import math
from enum import StrEnum

from pydantic import NonNegativeFloat, NonNegativeInt, PositiveFloat, PositiveInt

from app.schemas.base import Schema

# Claude Opus 5.6 charges $4.00 for a million input tokens and $0.20 if they come from the cache.
CACHED_INPUT_DISCOUNT = 20
OUTPUT_COSTS = 5  # times the price of input


class Budget(Schema):
    """Hard limits for one agent run or one task."""

    max_turns: PositiveInt
    max_tool_calls: NonNegativeInt
    max_input_tokens: NonNegativeInt
    max_output_tokens: NonNegativeInt
    max_seconds: PositiveFloat


class Usage(Schema):
    turns: NonNegativeInt = 0
    tool_calls: NonNegativeInt = 0
    input_tokens: NonNegativeInt = 0  # everything the model read, cached or not
    cached_input_tokens: NonNegativeInt = 0  # the part of it that came from the cache and costs less
    output_tokens: NonNegativeInt = 0
    seconds: NonNegativeFloat = 0.0

    @property
    def charged_input_tokens(self) -> int:
        """Input weighted by price, so that the limit is a limit on money.

        Every turn sends the whole conversation again. Counting the repeated part in full would stop a run
        that costs little.
        """
        cached = self.cached_input_tokens
        return self.input_tokens - cached + math.ceil(cached / CACHED_INPUT_DISCOUNT)

    @property
    def units(self) -> int:
        """One number for the price: input counts once, output five times, as in the price list."""
        return self.charged_input_tokens + OUTPUT_COSTS * self.output_tokens

    def plus(self, other: "Usage") -> "Usage":
        return Usage(
            turns=self.turns + other.turns,
            tool_calls=self.tool_calls + other.tool_calls,
            input_tokens=self.input_tokens + other.input_tokens,
            cached_input_tokens=self.cached_input_tokens + other.cached_input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            seconds=self.seconds + other.seconds,
        )

    def over(self, budget: Budget) -> tuple[str, ...]:
        """The limits this usage passes.

        The runtime asks before each call, with that call's worst case already added, so a limit stops
        the call that would break it and not the one after.
        """
        limits = {
            "turns": (self.turns, budget.max_turns),
            "tool_calls": (self.tool_calls, budget.max_tool_calls),
            "input_tokens": (self.charged_input_tokens, budget.max_input_tokens),
            "output_tokens": (self.output_tokens, budget.max_output_tokens),
            "seconds": (self.seconds, budget.max_seconds),
        }
        return tuple(name for name, (used, limit) in limits.items() if used > limit)


NO_USAGE = Usage()


class Failure(StrEnum):
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    INVALID_OUTPUT = "invalid_output"
    INVALID_INPUT = "invalid_input"
    REFUSED = "refused"
    PERMISSION_DENIED = "permission_denied"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CANCELLED = "cancelled"


class Outcome(StrEnum):
    COMPLETED = "completed"
    CAPPED = "capped"  # stopped by a limit; whatever exists is incomplete
    FAILED = "failed"
