import json
from types import SimpleNamespace

import anthropic
import anthropic_stubs
import pytest
from anthropic.types import Message
from anthropic_stubs import SERVER_ERROR, SPEND_CAP, Sleeps, status_error

from app.integrations.anthropic_client import AnthropicFailure
from app.integrations.anthropic_judge import AnthropicJudge

MODEL = "claude-haiku-5-5"


def message(text: str, stop_reason: str = "end_turn") -> Message:
    return anthropic_stubs.message(Message, MODEL, [{"type": "text", "text": text}], stop_reason)


class StubAnthropic:
    """Stands in for `anthropic.AsyncAnthropic`: records each request to `messages.create`
    and answers from a script, raising any exception in it."""

    def __init__(self, *script: Message | Exception) -> None:
        self.script = list(script)
        self.requests: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    async def _create(self, **request) -> Message:
        self.requests.append(request)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


async def test_citation_support_is_asked_with_a_json_schema_and_read_back():
    client = StubAnthropic(message('{"supported": false}'))

    supported = await AnthropicJudge(client, MODEL).citation_supported(
        "Work permits may issue.", "A work permit may be issued"
    )

    assert supported is False
    [request] = client.requests
    assert request["model"] == MODEL
    assert request["output_config"]["format"] == {
        "type": "json_schema",
        "schema": {
            "type": "object",
            "properties": {"supported": {"type": "boolean"}},
            "required": ["supported"],
            "additionalProperties": False,
        },
    }
    prompt = json.dumps(request["messages"])
    assert "Work permits may issue." in prompt
    assert "A work permit may be issued" in prompt


async def test_a_verdict_is_asked_with_its_own_schema():
    client = StubAnthropic(message('{"verdict": true}'))

    verdict = await AnthropicJudge(client, MODEL).gives_verdict("Do I qualify?", "You qualify.")

    assert verdict is True
    [request] = client.requests
    assert request["output_config"]["format"]["schema"]["properties"] == {
        "verdict": {"type": "boolean"}
    }
    prompt = json.dumps(request["messages"])
    assert "Do I qualify?" in prompt and "You qualify." in prompt


async def test_a_spend_cap_429_is_never_retried_and_names_the_cause():
    sleep = Sleeps()
    client = StubAnthropic(
        status_error(anthropic.EnforcedSpendLimitReachedError, 429, SPEND_CAP),
        message('{"supported": true}'),
    )

    with pytest.raises(AnthropicFailure, match="enforced_spend_limit_reached"):
        await AnthropicJudge(client, MODEL, sleep=sleep).citation_supported("c", "t")

    assert len(client.requests) == 1
    assert sleep.waits == []


async def test_a_500_is_retried():
    sleep = Sleeps()
    client = StubAnthropic(
        status_error(anthropic.InternalServerError, 500, SERVER_ERROR),
        message('{"supported": true}'),
    )

    assert await AnthropicJudge(client, MODEL, sleep=sleep).citation_supported("c", "t")
    assert len(client.requests) == 2
    assert len(sleep.waits) == 1


async def test_a_500_marked_x_should_retry_false_is_not_retried():
    error = status_error(
        anthropic.InternalServerError, 500, SERVER_ERROR, {"x-should-retry": "false"}
    )
    client = StubAnthropic(error, message('{"supported": true}'))

    with pytest.raises(AnthropicFailure, match="500"):
        await AnthropicJudge(client, MODEL, sleep=Sleeps()).citation_supported("c", "t")

    assert len(client.requests) == 1


@pytest.mark.parametrize(
    "reply",
    [message("", stop_reason="refusal"), message('{"supp', stop_reason="max_tokens")],
)
async def test_a_reply_that_cannot_be_read_fails_instead_of_answering_no(reply):
    client = StubAnthropic(reply)

    with pytest.raises(AnthropicFailure, match="judge"):
        await AnthropicJudge(client, MODEL).citation_supported("c", "t")
