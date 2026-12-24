"""Claude answers with built-in citations, behind the AnswerModel port (ADR 0001).

Each segment goes in as a `search_result` block with citations enabled; each cited span
comes back as a `search_result_location` naming the segment by its index.
"""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import anthropic

from app.domain.answers import ModelAnswer, ModelPart, Usage
from app.domain.corpus import SegmentView

log = logging.getLogger(__name__)

MAX_TOKENS = 4096
# This is the only retry layer (`send_with_retries`, which the judge shares): the client is
# built with the SDK's retries off (`anthropic_client`), because the SDK would also retry a
# spend-cap 429, which can never succeed.
MAX_ATTEMPTS = 3
FIRST_WAIT_SECONDS = 1.0
MAX_WAIT_SECONDS = 30.0
# A 429's retry-after is honoured exactly up to this; asked to wait longer, we fail instead.
MAX_RETRY_AFTER_SECONDS = 60.0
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


class AnthropicFailure(Exception):
    """A request to Claude failed in a way retrying here did not fix. The message names why."""


def anthropic_client(api_key: str | None = None) -> anthropic.AsyncAnthropic:
    """The async client, with SDK retries off so AnthropicAnswerer is the one retry layer.

    Without `api_key` the SDK finds credentials itself (ANTHROPIC_API_KEY or `ant auth login`).
    """
    return anthropic.AsyncAnthropic(api_key=api_key, max_retries=0)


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


async def send_with_retries[T](
    send: Callable[[], Awaitable[T]], sleep: Callable[[float], Awaitable[None]]
) -> T:
    """Send a request, retrying only what retrying can fix (issue #39 policy).

    Raises AnthropicFailure, naming the cause, when retrying cannot help or attempts run out.
    The answerer and the judge both send through this, so they share one retry layer.
    """
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return await send()
        except anthropic.APIError as exc:
            wait = _retry_wait(exc, attempt)
            if wait is None or attempt == MAX_ATTEMPTS:
                raise AnthropicFailure(_describe(exc)) from exc
            log.warning("Anthropic attempt %d failed (%s); retrying in %.1fs", attempt, exc, wait)
            await sleep(wait)
    raise AssertionError("unreachable: the last attempt returns or raises")


def _part(block: Any) -> ModelPart:
    cites = tuple(
        (citation.search_result_index, citation.cited_text)
        for citation in block.citations or ()
        if citation.type == "search_result_location"
    )
    return ModelPart(block.text, cites)


def _retry_wait(exc: anthropic.APIError, attempt: int) -> float | None:
    """Seconds to wait before retrying, or None when retrying cannot help (issue #39 policy)."""
    backoff = min(FIRST_WAIT_SECONDS * 2 ** (attempt - 1), MAX_WAIT_SECONDS)
    jittered = backoff * (0.5 + random.random() / 2)
    if isinstance(exc, anthropic.APIConnectionError):  # dropped connections and timeouts
        return jittered
    if not isinstance(exc, anthropic.APIStatusError):
        return None
    if exc.error_code == "enforced_spend_limit_reached":
        return None  # the monthly spend cap: no wait clears it
    if exc.response.headers.get("x-should-retry") == "false":
        return None
    if exc.status_code == 429:
        retry_after = _retry_after(exc)
        if retry_after is None:
            return jittered
        return retry_after if retry_after <= MAX_RETRY_AFTER_SECONDS else None
    if exc.status_code in (408, 409) or exc.status_code >= 500:  # 529 is overload
        return jittered
    return None


def _retry_after(exc: anthropic.APIStatusError) -> float | None:
    """The retry-after header in seconds, if there is a numeric one."""
    try:
        return float(exc.response.headers["retry-after"])
    except (KeyError, ValueError):
        return None


def _describe(exc: anthropic.APIError) -> str:
    if not isinstance(exc, anthropic.APIStatusError):
        return f"Anthropic request failed: {exc}"
    if exc.error_code == "enforced_spend_limit_reached":
        return (
            "Anthropic spend limit reached (enforced_spend_limit_reached): requests fail "
            "until the limit resets or is raised in the Claude Console"
        )
    described = f"Anthropic API error {exc.status_code} ({exc.type}): {exc.api_message or exc}"
    retry_after = _retry_after(exc) if exc.status_code == 429 else None
    if retry_after is not None and retry_after > MAX_RETRY_AFTER_SECONDS:
        described += (
            f"; the server asked to retry after {retry_after:g}s, longer than the"
            f" {MAX_RETRY_AFTER_SECONDS:g}s this waits, so it was not retried"
        )
    return described
