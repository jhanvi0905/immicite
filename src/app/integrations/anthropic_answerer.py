"""Claude answers with built-in citations, behind the AnswerModel port (ADR 0001).

Each segment goes in as a `search_result` block with citations enabled; each cited span
comes back as a `search_result_location` naming the segment by its index.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from app.domain.answers import ModelAnswer, ModelPart, Usage
from app.domain.corpus import SegmentView
from app.integrations.anthropic_client import send_with_retries

MAX_TOKENS = 4096
# Server-side refusal fallback: on a policy decline the API re-runs the request on the
# model's default fallback inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM_PROMPT = """\
You answer questions about Canadian immigration rules for licensed practitioners, using only \
the search results provided.

- Answer only from the search results. Never add facts from general knowledge.
- Cite every factual sentence.
- When results at different authority levels (Act, Regulations, ministerial instructions, \
officer instructions, public guidance) differ, say so and cite both.
- Never say whether the asker qualifies or will be approved. State the rules that apply.
- When the search results do not support an answer, say in one or two sentences what is \
missing, and give no answer.
- Be concise."""


class AnthropicAnswerer:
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

    async def answer(self, question: str, segments: Sequence[SegmentView]) -> ModelAnswer:
        request = self._request(question, segments)
        response = await send_with_retries(
            lambda: self._client.beta.messages.create(**request), self._sleep
        )
        return ModelAnswer(
            parts=tuple(_part(block) for block in response.content if block.type == "text"),
            usage=Usage(
                response.model,
                response.usage.input_tokens,
                response.usage.output_tokens,
                requested_model=self._model,
            ),
            stop_reason=response.stop_reason or "",
        )

    def _request(self, question: str, segments: Sequence[SegmentView]) -> dict[str, Any]:
        results = [
            {
                "type": "search_result",
                "source": segment.url,
                "title": segment.citation_title,
                # The context carries the parents' lead-in a subclause reads on from.
                "content": [
                    {"type": "text", "text": text}
                    for text in (segment.context, segment.body)
                    if text
                ],
                "citations": {"enabled": True},
            }
            for segment in segments
        ]
        return {
            "model": self._model,
            "max_tokens": MAX_TOKENS,
            "system": SYSTEM_PROMPT,
            "messages": [
                {"role": "user", "content": [*results, {"type": "text", "text": question}]}
            ],
            "output_config": {"effort": "medium"},
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
        }


def _part(block: Any) -> ModelPart:
    cites = tuple(
        (citation.search_result_index, citation.cited_text)
        for citation in block.citations or ()
        if citation.type == "search_result_location"
    )
    return ModelPart(block.text, cites)
