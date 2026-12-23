"""The Claude API behind the ``ModelClient`` port.

One call, no retries: the runtime decides about those, because it knows the limits. What the model demands
(checked against the documentation in December 2026):

- no ``temperature`` and no forced ``tool_choice``: both are rejected;
- thinking cannot be switched off; the effort is the control, and its default differs by model;
- a refused request is repeated once by the provider on a model it chooses (``fallbacks``).
"""

from typing import Any, cast

import anthropic
from anthropic.types.beta import BetaMessage
from pydantic import SecretStr

from app.harness.model import ModelCallFailed, ModelRequest
from app.schemas.run import Failure

_BETAS = ["server-side-fallback-2026-07-01"]
_CONNECT_S = 10.0


class ClaudeClient:
    def __init__(self, api_key: SecretStr, **options: Any) -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key.get_secret_value(), max_retries=0, **options)

    async def send(self, request: ModelRequest) -> BetaMessage:
        profile = request.profile
        try:
            # Streamed, so that a long answer does not look like a dead connection. Tool inputs here are
            # short, so there is no need to receive them early and unchecked (eager_input_streaming).
            async with self._client.beta.messages.stream(
                model=profile.model,
                max_tokens=profile.max_output_tokens,
                system=request.system,
                messages=list(request.messages),
                tools=list(request.tools),
                thinking={"type": "adaptive"},
                output_config={
                    "effort": profile.effort,
                    "format": {"type": "json_schema", "schema": dict(request.output_schema)},
                },
                cache_control={"type": "ephemeral"},
                fallbacks="default",
                betas=_BETAS,
                timeout=anthropic.Timeout(profile.timeout_s, connect=_CONNECT_S),
            ) as stream:
                return cast(BetaMessage, await stream.get_final_message())
        except anthropic.APITimeoutError as error:
            raise ModelCallFailed(Failure.TIMEOUT) from error
        except anthropic.APIConnectionError as error:
            raise ModelCallFailed(Failure.UNAVAILABLE) from error
        except anthropic.APIStatusError as error:
            raise ModelCallFailed(_failure(error), _retry_after(error)) from error

    async def close(self) -> None:
        await self._client.close()


def _failure(error: anthropic.APIStatusError) -> Failure:
    if error.status_code == 429:
        return Failure.RATE_LIMITED
    if error.status_code >= 500:
        return Failure.UNAVAILABLE
    if error.status_code in (401, 402, 403):
        return Failure.PERMISSION_DENIED
    return Failure.INVALID_INPUT


def _retry_after(error: anthropic.APIStatusError) -> float | None:
    try:
        return max(0.0, float(error.response.headers.get("retry-after", "")))
    except ValueError:
        return None
