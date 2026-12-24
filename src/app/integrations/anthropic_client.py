"""The shared plumbing for calls to Claude: the client and the one retry layer (issue #39
policy). The answerer and the eval's judge both send through it.
"""

import logging
import random
from collections.abc import Awaitable, Callable

import anthropic

log = logging.getLogger(__name__)

# This is the only retry layer (`send_with_retries`): the client is built with the SDK's
# retries off (`anthropic_client`), because the SDK would also retry a spend-cap 429, which
# can never succeed.
MAX_ATTEMPTS = 3
FIRST_WAIT_SECONDS = 1.0
MAX_WAIT_SECONDS = 30.0
# A 429's retry-after is honoured exactly up to this; asked to wait longer, we fail instead.
MAX_RETRY_AFTER_SECONDS = 60.0


class AnthropicFailure(Exception):
    """A request to Claude failed in a way retrying here did not fix. The message names why."""


def anthropic_client(api_key: str | None = None) -> anthropic.AsyncAnthropic:
    """The async client, with SDK retries off so `send_with_retries` is the one
    retry layer.

    Without `api_key` the SDK finds credentials itself (ANTHROPIC_API_KEY or `ant auth login`).
    """
    return anthropic.AsyncAnthropic(api_key=api_key, max_retries=0)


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
