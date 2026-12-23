"""The adapter for the Claude API, against recorded shapes of its HTTP interface. No real call is made."""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from app.adapters.claude import ClaudeClient
from app.harness.contracts import ModelProfile
from app.harness.model import ModelCallFailed, ModelRequest, usage_of
from app.schemas.run import Failure

REQUEST = ModelRequest(
    profile=ModelProfile(model="claude-opus-5-6", effort="medium", max_output_tokens=2000, timeout_s=5),
    system="Rules",
    messages=({"role": "user", "content": "{}"},),
    tools=({"name": "echo", "description": "d", "input_schema": {"type": "object"}, "strict": True},),
    output_schema={"type": "object", "properties": {}, "additionalProperties": False},
)
EVENTS: list[dict[str, Any]] = [
    {
        "type": "message_start",
        "message": {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-6",
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {
                "input_tokens": 10,
                "cache_creation_input_tokens": 200,
                "cache_read_input_tokens": 3000,
                "output_tokens": 1,
            },
        },
    },
    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": '{"a":'}},
    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "1}"}},
    {"type": "content_block_stop", "index": 0},
    {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 42}},
    {"type": "message_stop"},
]
STREAM = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in EVENTS)


def client(answer: Callable[[httpx2.Request], httpx2.Response]) -> ClaudeClient:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    return ClaudeClient(SecretStr("test-key"), http_client=http)


async def test_a_streamed_reply_becomes_one_message() -> None:
    sent: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=STREAM)

    reply = await client(answer).send(REQUEST)
    assert (reply.stop_reason, reply.content[0].type) == ("end_turn", "text")
    used = usage_of(reply)
    assert (used.input_tokens, used.cached_input_tokens, used.output_tokens) == (3210, 3000, 42)

    body = json.loads(sent[0].content)
    assert not {"temperature", "top_p", "top_k", "tool_choice"} & body.keys()  # each of them is an error
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["schema"] == REQUEST.output_schema
    assert (body["max_tokens"], body["fallbacks"], body["stream"]) == (2000, "default", True)
    assert "server-side-fallback-2026-07-01" in sent[0].headers["anthropic-beta"]


@pytest.mark.parametrize(
    ("status", "headers", "failure", "wait"),
    [
        (429, {"retry-after": "7"}, Failure.RATE_LIMITED, 7.0),
        (529, {}, Failure.UNAVAILABLE, None),
        (500, {"retry-after": "soon"}, Failure.UNAVAILABLE, None),
        (401, {}, Failure.PERMISSION_DENIED, None),
        (402, {}, Failure.PERMISSION_DENIED, None),
        (400, {}, Failure.INVALID_INPUT, None),
    ],
)
async def test_an_error_becomes_a_failure_after_one_try(
    status: int, headers: dict[str, str], failure: Failure, wait: float | None
) -> None:
    tries = 0

    def answer(_: httpx2.Request) -> httpx2.Response:
        nonlocal tries
        tries += 1
        body = {"type": "error", "error": {"type": "some_error", "message": "MARKER"}}
        return httpx2.Response(status, headers=headers, json=body)

    with pytest.raises(ModelCallFailed) as caught:
        await client(answer).send(REQUEST)
    assert (caught.value.failure, caught.value.retry_after_s) == (failure, wait)
    assert tries == 1  # the runtime decides about retries, because it knows the limits
    assert "MARKER" not in str(caught.value)


@pytest.mark.parametrize(
    ("error", "failure"),
    [
        (httpx2.ReadTimeout("slow"), Failure.TIMEOUT),
        (httpx2.ConnectError("no route"), Failure.UNAVAILABLE),
    ],
)
async def test_a_lost_connection_becomes_a_failure(error: Exception, failure: Failure) -> None:
    def answer(_: httpx2.Request) -> httpx2.Response:
        raise error

    with pytest.raises(ModelCallFailed) as caught:
        await client(answer).send(REQUEST)
    assert caught.value.failure is failure
