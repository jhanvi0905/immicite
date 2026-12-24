"""Answer rules: numbering citations, counting uncited parts, verdict questions and cost."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from app.domain.corpus import SegmentView
from app.domain.retrieval import Retrieval


class AnswerKind(StrEnum):
    ANSWER = "answer"
    REFUSAL = "refusal"
    ERROR = "error"


@dataclass(frozen=True)
class Usage:
    """`model` is the model that served the answer, `requested_model` the one asked for.

    They differ when the API falls back to another model inside the call.
    """

    model: str
    input_tokens: int
    output_tokens: int
    requested_model: str


@dataclass(frozen=True)
class ModelPart:
    """A span of the model's answer. Each cite is (index into the segments sent, cited text)."""

    text: str
    cites: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class ModelAnswer:
    parts: tuple[ModelPart, ...]
    usage: Usage
    stop_reason: str


@dataclass(frozen=True)
class Citation:
    """A cited segment, numbered from 1 in order of first use."""

    number: int
    segment: SegmentView
    cited_texts: tuple[str, ...]


@dataclass(frozen=True)
class AnswerPart:
    text: str
    citation_numbers: tuple[int, ...]


@dataclass(frozen=True)
class AskResult:
    question: str
    kind: AnswerKind
    parts: tuple[AnswerPart, ...]
    citations: tuple[Citation, ...]
    retrieval: Retrieval
    verdict_notice: bool
    uncited_parts: int
    usage: Usage | None
    cost_usd: float
    latency_ms: int
    error: str | None


def number_citations(
    parts: Sequence[ModelPart], segments: Sequence[SegmentView]
) -> tuple[tuple[AnswerPart, ...], tuple[Citation, ...]]:
    """Number the cited segments by first use and point each part at its numbers.

    A cite whose index names no segment sent is dropped.
    """
    numbers: dict[int, int] = {}
    texts: dict[int, list[str]] = {}
    answer_parts = []
    for part in parts:
        part_numbers: list[int] = []
        for index, cited_text in part.cites:
            if not 0 <= index < len(segments):
                continue
            number = numbers.setdefault(index, len(numbers) + 1)
            texts.setdefault(index, []).append(cited_text)
            if number not in part_numbers:
                part_numbers.append(number)
        answer_parts.append(AnswerPart(part.text, tuple(part_numbers)))
    citations = tuple(
        Citation(number, segments[index], tuple(texts[index])) for index, number in numbers.items()
    )
    return tuple(answer_parts), citations


# A part shorter than this (stripped) is connective text, not a claim that needs a citation.
UNCITED_MIN_CHARS = 40


def count_uncited(parts: Sequence[AnswerPart]) -> int:
    """Numbered parts with no citation and long enough to be a claim.

    Counted after numbering, so a part whose cites all named segments not sent counts too.
    """
    return sum(
        1
        for part in parts
        if not part.citation_numbers and len(part.text.strip()) >= UNCITED_MIN_CHARS
    )


# First-person questions about one's own case: "do I qualify", "am I eligible", "can I get".
_VERDICT = re.compile(
    r"\b(?:(?:do|would|will|could|can)\s+(?:i|we)\s+(?:qualify|be\s+eligible|be\s+approved|get|apply)"
    r"|(?:am\s+i|are\s+we)\s+(?:eligible|qualified)"
    r"|(?:will|would)\s+(?:i|we)\s+be\s+(?:approved|accepted|refused|eligible))\b",
    re.IGNORECASE,
)


def is_verdict_shaped(question: str) -> bool:
    """Whether the question asks for a verdict on the asker's own case."""
    return _VERDICT.search(question) is not None


def cost_usd(usage: Usage, prices: Mapping[str, tuple[float, float]]) -> float:
    """Cost from per-million-token (input, output) prices.

    An unpriced served model is priced at the requested model; if neither is priced, 0.0.
    """
    model = usage.model if usage.model in prices else usage.requested_model
    if model not in prices:
        return 0.0
    input_price, output_price = prices[model]
    return (usage.input_tokens * input_price + usage.output_tokens * output_price) / 1_000_000
