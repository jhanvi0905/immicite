"""Cited answers: retrieve segments, ask the model, number its citations, apply the rules."""

import time
from collections.abc import Callable, Mapping
from dataclasses import replace

from app.domain.answers import (
    AnswerKind,
    AskResult,
    cost_usd,
    count_uncited,
    is_verdict_shaped,
    number_citations,
)
from app.domain.ports import AnswerModel, Embedder, SegmentSearch
from app.services.retrieval import retrieve


async def ask(
    question: str,
    *,
    search: SegmentSearch,
    embedder: Embedder,
    model: AnswerModel,
    prices: Mapping[str, tuple[float, float]],
    clock: Callable[[], float] = time.perf_counter,
) -> AskResult:
    """Answer from the retrieved segments. Never raises for a model failure: that is an ERROR."""
    started = clock()
    retrieval = await retrieve(question, search, embedder)
    segments = [found.segment for found in retrieval.segments]
    empty = AskResult(
        question=question,
        kind=AnswerKind.ERROR,
        parts=(),
        citations=(),
        retrieval=retrieval,
        verdict_notice=is_verdict_shaped(question),
        uncited_parts=0,
        usage=None,
        cost_usd=0.0,
        latency_ms=0,
        error=None,
    )
    try:
        answer = await model.answer(question, segments)
    except Exception as exc:  # noqa: BLE001  any model failure is reported, not raised
        return replace(empty, error=str(exc) or type(exc).__name__, latency_ms=_ms(clock, started))

    if answer.stop_reason == "refusal":
        # The model declined; whatever it wrote before stopping is not shown.
        return replace(
            empty,
            kind=AnswerKind.REFUSAL,
            usage=answer.usage,
            cost_usd=cost_usd(answer.usage, prices),
            latency_ms=_ms(clock, started),
        )

    if answer.stop_reason == "max_tokens":
        return replace(
            empty,
            error="the answer was cut off at max_tokens",
            usage=answer.usage,
            cost_usd=cost_usd(answer.usage, prices),
            latency_ms=_ms(clock, started),
        )

    parts, citations = number_citations(answer.parts, segments)
    return replace(
        empty,
        # An answer that cites nothing is not trusted as an answer.
        kind=AnswerKind.ANSWER if citations else AnswerKind.REFUSAL,
        parts=parts,
        citations=citations,
        uncited_parts=count_uncited(answer.parts),
        usage=answer.usage,
        cost_usd=cost_usd(answer.usage, prices),
        latency_ms=_ms(clock, started),
    )


def _ms(clock: Callable[[], float], started: float) -> int:
    return round((clock() - started) * 1000)
