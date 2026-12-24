"""Stand-ins shared by the tests of the code that calls Claude: replies, API errors and a
sleep that records its waits instead of waiting."""

import httpx2
from pydantic import BaseModel


def message[M: BaseModel](
    cls: type[M],
    model: str,
    content: list[dict],
    stop_reason: str = "end_turn",
    usage: tuple[int, int] = (300, 10),
) -> M:
    """A reply from Claude as the SDK type `cls` (Message, or BetaMessage for beta calls)."""
    return cls.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": model,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": usage[0], "output_tokens": usage[1]},
            "content": content,
        }
    )


def status_error(cls, status: int, body: dict, headers: dict | None = None) -> Exception:
    """The SDK's exception `cls` for an HTTP error with this status, body and headers."""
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


class Sleeps:
    """Records each wait asked for, and returns at once."""

    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)
