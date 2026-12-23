"""The port to the language model.

It uses the Claude SDK's own message types on purpose. A reply contains blocks, such as signed thinking,
that must go back to the API unchanged, and a translation into our own types would lose them.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from anthropic.types.beta import BetaMessage, BetaMessageParam, BetaToolParam

from app.harness.contracts import ModelProfile
from app.schemas.run import Failure, Usage


@dataclass(frozen=True)
class ModelRequest:
    profile: ModelProfile
    system: str
    messages: Sequence[BetaMessageParam]
    tools: Sequence[BetaToolParam]
    output_schema: Mapping[str, object]


class ModelCallFailed(Exception):
    def __init__(self, failure: Failure, retry_after_s: float | None = None) -> None:
        super().__init__(failure.value)
        self.failure = failure
        self.retry_after_s = retry_after_s


class ModelClient(Protocol):
    async def send(self, request: ModelRequest) -> BetaMessage:
        """One call without retries. Raises ``ModelCallFailed``; the runtime decides what happens next."""
        ...


def usage_of(reply: BetaMessage) -> Usage:
    """What a reply cost. The API counts cached input separately; the limits count all of it."""
    cached = reply.usage.cache_read_input_tokens or 0
    return Usage(
        turns=1,
        input_tokens=reply.usage.input_tokens + (reply.usage.cache_creation_input_tokens or 0) + cached,
        cached_input_tokens=cached,
        output_tokens=reply.usage.output_tokens,
    )


def estimate_tokens(text: str) -> int:
    """A cautious guess before the first call: a token for every three bytes.

    That is about 0.7 tokens for each Cyrillic letter. After a reply the runtime uses the API's own count.
    """
    return math.ceil(len(text.encode()) / 3)
