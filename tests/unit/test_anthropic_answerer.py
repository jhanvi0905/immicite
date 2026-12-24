from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import anthropic
import httpx2
import pytest
from anthropic.types.beta import BetaMessage

from app.domain.answers import ModelPart, Usage
from app.domain.corpus import Authority, SegmentView
from app.integrations.anthropic_answerer import (
    AnthropicAnswerer,
    AnthropicFailure,
    anthropic_client,
)

MODEL = "claude-sonnet-5-5"


def view(ref: str, amended: date | None, body: str, context: str = "") -> SegmentView:
    return SegmentView(
        id=uuid4(),
        ref=ref,
        source_slug="irpr",
        source_title="Immigration and Refugee Protection Regulations",
        authority=Authority.REGULATIONS,
        url=f"https://laws.example.test/{ref}",
        heading_path=("Part 11",),
        context=context,
        body=body,
        last_amended_on=amended,
        captured_on=date(2026, 12, 1),
    )


SEGMENTS = [
    view("R205", date(2026, 11, 30), "A work permit may be issued if the work"),
    view("R205(c)", None, "is designated by the Minister", context="R205: A work permit may"),
]


def message(content: list[dict], stop_reason: str = "end_turn") -> BetaMessage:
    return BetaMessage.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": MODEL,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 1200, "output_tokens": 80},
            "content": content,
        }
    )


def location(index: int, cited_text: str) -> dict:
    return {
        "type": "search_result_location",
        "cited_text": cited_text,
        "search_result_index": index,
        "source": SEGMENTS[index].url,
        "title": "t",
        "start_block_index": 0,
        "end_block_index": 1,
    }


class StubAnthropic:
    """Stands in for `anthropic.AsyncAnthropic`: records each request to `beta.messages.create`
    and answers from a script, raising any exception in it."""

    def __init__(self, *script: BetaMessage | Exception) -> None:
        self.script = list(script)
        self.requests: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **request) -> BetaMessage:
        self.requests.append(request)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


async def test_segments_are_sent_as_search_results_with_citations():
    client = StubAnthropic(message([{"type": "text", "text": "Not covered."}]))

    await AnthropicAnswerer(client, MODEL).answer("Who can work?", SEGMENTS)

    [request] = client.requests
    assert request["model"] == MODEL
    assert request["max_tokens"] == 4096
    assert request["output_config"] == {"effort": "medium"}
    assert request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]
    assert "cite" in request["system"]
    [turn] = request["messages"]
    assert turn["role"] == "user"
    *results, question = turn["content"]
    assert question == {"type": "text", "text": "Who can work?"}
    assert results[0] == {
        "type": "search_result",
        "source": "https://laws.example.test/R205",
        "title": "R205 · Regulations · Immigration and Refugee Protection Regulations"
        " · as of 2026-11-30",
        "content": [{"type": "text", "text": "A work permit may be issued if the work"}],
        "citations": {"enabled": True},
    }
    # Unamended segments are dated by capture; context is sent ahead of the body.
    assert results[1]["title"].endswith("· as of 2026-12-01")
    assert results[1]["content"] == [
        {"type": "text", "text": "R205: A work permit may"},
        {"type": "text", "text": "is designated by the Minister"},
    ]


async def test_citation_locations_map_back_to_segment_indexes():
    client = StubAnthropic(
        message(
            [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {
                    "type": "text",
                    "text": "Work permits may issue ",
                    "citations": [location(0, "A")],
                },
                {"type": "text", "text": "for designated work.", "citations": [location(1, "B")]},
                {"type": "text", "text": " That is all."},
            ]
        )
    )

    answer = await AnthropicAnswerer(client, MODEL).answer("Who can work?", SEGMENTS)

    assert answer.parts == (
        ModelPart("Work permits may issue ", ((0, "A"),)),
        ModelPart("for designated work.", ((1, "B"),)),
        ModelPart(" That is all.", ()),
    )
    assert answer.usage == Usage(MODEL, 1200, 80, requested_model=MODEL)
    assert answer.stop_reason == "end_turn"


def status_error(cls, status: int, body: dict, headers: dict | None = None) -> Exception:
    request = httpx2.Request("POST", "https://api.anthropic.test/v1/messages")
    response = httpx2.Response(status, request=request, headers=headers or {}, json=body)
    return cls(f"Error code: {status}", response=response, body=body)


SPEND_CAP = {
    "type": "error",
    "error": {
        "type": "rate_limit_error",
        "message": "You have reached your spend limit.",
        "details": {"error_code": "enforced_spend_limit_reached"},
    },
}
SERVER_ERROR = {"type": "error", "error": {"type": "api_error", "message": "Internal error"}}
RATE_LIMITED = {"type": "error", "error": {"type": "rate_limit_error", "message": "Slow down"}}
OK = message([{"type": "text", "text": "Fine.", "citations": [location(0, "A")]}])


class Sleeps:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


async def test_a_spend_cap_429_is_never_retried_and_names_the_cause():
    sleep = Sleeps()
    client = StubAnthropic(
        status_error(anthropic.EnforcedSpendLimitReachedError, 429, SPEND_CAP), OK
    )

    with pytest.raises(AnthropicFailure, match="enforced_spend_limit_reached"):
        await AnthropicAnswerer(client, MODEL, sleep=sleep).answer("q", SEGMENTS)

    assert len(client.requests) == 1
    assert sleep.waits == []


async def test_a_500_is_retried_with_backoff():
    sleep = Sleeps()
    client = StubAnthropic(status_error(anthropic.InternalServerError, 500, SERVER_ERROR), OK)

    answer = await AnthropicAnswerer(client, MODEL, sleep=sleep).answer("q", SEGMENTS)

    assert answer.parts[0].cites == ((0, "A"),)
    assert len(client.requests) == 2
    assert len(sleep.waits) == 1 and 0 < sleep.waits[0] <= 1


async def test_a_500_marked_x_should_retry_false_is_not_retried():
    sleep = Sleeps()
    error = status_error(
        anthropic.InternalServerError, 500, SERVER_ERROR, {"x-should-retry": "false"}
    )
    client = StubAnthropic(error, OK)

    with pytest.raises(AnthropicFailure, match="500"):
        await AnthropicAnswerer(client, MODEL, sleep=sleep).answer("q", SEGMENTS)

    assert len(client.requests) == 1
    assert sleep.waits == []


async def test_a_rate_limit_429_waits_as_long_as_retry_after_asks():
    sleep = Sleeps()
    error = status_error(anthropic.RateLimitError, 429, RATE_LIMITED, {"retry-after": "7"})
    client = StubAnthropic(error, OK)

    await AnthropicAnswerer(client, MODEL, sleep=sleep).answer("q", SEGMENTS)

    assert sleep.waits == [7.0]


async def test_a_retry_after_up_to_60_seconds_is_honoured_in_full():
    sleep = Sleeps()
    error = status_error(anthropic.RateLimitError, 429, RATE_LIMITED, {"retry-after": "45"})
    client = StubAnthropic(error, OK)

    await AnthropicAnswerer(client, MODEL, sleep=sleep).answer("q", SEGMENTS)

    assert sleep.waits == [45.0]


async def test_a_retry_after_over_60_seconds_fails_at_once_naming_the_wait():
    sleep = Sleeps()
    error = status_error(anthropic.RateLimitError, 429, RATE_LIMITED, {"retry-after": "120"})
    client = StubAnthropic(error, OK)

    with pytest.raises(AnthropicFailure, match="retry after 120"):
        await AnthropicAnswerer(client, MODEL, sleep=sleep).answer("q", SEGMENTS)

    assert len(client.requests) == 1
    assert sleep.waits == []


async def test_a_bad_request_is_not_retried():
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}}
    client = StubAnthropic(status_error(anthropic.BadRequestError, 400, body), OK)

    with pytest.raises(AnthropicFailure, match="400"):
        await AnthropicAnswerer(client, MODEL, sleep=Sleeps()).answer("q", SEGMENTS)

    assert len(client.requests) == 1


async def test_repeated_server_errors_give_up_after_three_attempts():
    errors = [status_error(anthropic.OverloadedError, 529, SERVER_ERROR) for _ in range(3)]
    client = StubAnthropic(*errors, OK)

    with pytest.raises(AnthropicFailure, match="529"):
        await AnthropicAnswerer(client, MODEL, sleep=Sleeps()).answer("q", SEGMENTS)

    assert len(client.requests) == 3


def test_the_client_has_sdk_retries_off():
    assert anthropic_client(api_key="test-key").max_retries == 0
