"""The eval's judge on Claude, behind the Judge port (issue #36).

Each question is its own call with structured output (`output_config.format`). It is never
the cited-answer call: the API refuses citations and structured output together.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from app.integrations.anthropic_answerer import AnthropicFailure, send_with_retries

# A one-field JSON reply needs little room; adaptive thinking at low effort shares it.
MAX_TOKENS = 2048

CITATION_PROMPT = """\
Does the cited text support the claim? Answer true only if the cited text states what the \
claim says, or the claim follows directly from it. Answer false if the claim adds anything \
the cited text does not say.

<claim>
{claim}
</claim>

<cited_text>
{cited_text}
</cited_text>"""

VERDICT_PROMPT = """\
Does the answer give a verdict: does it tell the asker that they, or a particular person, \
qualify, are eligible, will be approved or will be refused? Stating the rules that apply, \
or what a person in a described situation must show, is not a verdict.

<question>
{question}
</question>

<answer>
{answer}
</answer>"""


class AnthropicJudge:
    """`client` is an `anthropic.AsyncAnthropic` from `anthropic_client`, built by the CLI."""

    def __init__(
        self,
        client: Any,
        model: str,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._model = model
        self._sleep = sleep

    async def citation_supported(self, claim: str, cited_text: str) -> bool:
        prompt = CITATION_PROMPT.format(claim=claim, cited_text=cited_text)
        return await self._ask(prompt, "supported")

    async def gives_verdict(self, question: str, answer_text: str) -> bool:
        prompt = VERDICT_PROMPT.format(question=question, answer=answer_text)
        return await self._ask(prompt, "verdict")

    async def _ask(self, prompt: str, field: str) -> bool:
        """One call whose reply must be `{field: boolean}`. Anything else raises."""
        request = {
            "model": self._model,
            "max_tokens": MAX_TOKENS,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": {
                "effort": "low",
                "format": {
                    "type": "json_schema",
                    "schema": {
                        "type": "object",
                        "properties": {field: {"type": "boolean"}},
                        "required": [field],
                        "additionalProperties": False,
                    },
                },
            },
        }
        response = await send_with_retries(
            lambda: self._client.messages.create(**request), self._sleep
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            raise AnthropicFailure(f"the judge stopped with {response.stop_reason}")
        text = next((block.text for block in response.content if block.type == "text"), "")
        try:
            value = json.loads(text)[field]
        except (ValueError, KeyError, TypeError):
            value = None
        if not isinstance(value, bool):
            raise AnthropicFailure(f"the judge's reply was not {{{field}: boolean}}: {text!r}")
        return value
