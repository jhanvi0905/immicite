"""Cited answers: retrieve segments, ask the model, number its citations, apply the rules."""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import replace

from app.domain.answers import (
    AnswerKind,
    AskResult,
    Usage,
    cost_usd,
    count_uncited,
    is_verdict_shaped,
    number_citations,
)
from app.domain.ports import AnswerModel, Embedder, SegmentSearch, TraceStore
from app.domain.retrieval import Retrieval
from app.services.retrieval import retrieve

logger = logging.getLogger(__name__)


async def ask(
    question: str,
    *,
    search: SegmentSearch,
    embedder: Embedder,
    model: AnswerModel,
    prices: Mapping[str, tuple[float, float]],
    clock: Callable[[], float] = time.perf_counter,
    traces: TraceStore | None = None,
) -> AskResult:
    """Answer from the retrieved segments. A retrieval or model failure is an ERROR, not raised.

    Every result, errors included, is recorded in `traces` when one is given. A failure to
    record is logged; the result is still returned.
    """
    result = await _answer(question, search, embedder, model, prices, clock)
    if traces is not None:
        try:
            await traces.record(result)
        except Exception:  # a lost trace must not lose the answer
            logger.exception("could not record the trace for this answer")
    return result


async def _answer(
    question: str,
    search: SegmentSearch,
    embedder: Embedder,
    model: AnswerModel,
    prices: Mapping[str, tuple[float, float]],
    clock: Callable[[], float],
) -> AskResult:
    started = clock()
    # An error with nothing to show; each outcome below replaces what it has.
    base = AskResult(
        question=question,
        kind=AnswerKind.ERROR,
        parts=(),
        citations=(),
        retrieval=Retrieval(question, ()),
        verdict_notice=is_verdict_shaped(question),
        uncited_parts=0,
        usage=None,
        cost_usd=0.0,
        latency_ms=0,
        error=None,
    )
    try:
        retrieval = await retrieve(question, search, embedder)
    except Exception as exc:  # noqa: BLE001  a search or embedder failure is reported, not raised
        return _failed(base, exc, clock, started)
    base = replace(base, retrieval=retrieval)
    segments = [found.segment for found in retrieval.segments]
    try:
        answer = await model.answer(question, segments)
    except Exception as exc:  # noqa: BLE001  any model failure is reported, not raised
        return _failed(base, exc, clock, started)

    def answered(**fields: object) -> AskResult:
        """The result for a call that returned: its usage, cost and latency, plus `fields`."""
        return replace(
            base,
            usage=answer.usage,
            cost_usd=_cost(answer.usage, prices),
            latency_ms=_ms(clock, started),
            **fields,
        )

    if answer.stop_reason == "refusal":
        # The model declined; whatever it wrote before stopping is not shown.
        return answered(kind=AnswerKind.REFUSAL)

    if answer.stop_reason == "max_tokens":
        return answered(error="the answer was cut off at max_tokens")

    parts, citations = number_citations(answer.parts, segments)
    return answered(
        # An answer that cites nothing is not trusted as an answer.
        kind=AnswerKind.ANSWER if citations else AnswerKind.REFUSAL,
        parts=parts,
        citations=citations,
        uncited_parts=count_uncited(parts),
    )


def _failed(
    base: AskResult, exc: Exception, clock: Callable[[], float], started: float
) -> AskResult:
    return replace(base, error=str(exc) or type(exc).__name__, latency_ms=_ms(clock, started))


def _cost(usage: Usage, prices: Mapping[str, tuple[float, float]]) -> float:
    if usage.model not in prices:
        logger.warning(
            "no price for served model %s; costing at requested model %s",
            usage.model,
            usage.requested_model,
        )
    return cost_usd(usage, prices)


def _ms(clock: Callable[[], float], started: float) -> int:
    return round((clock() - started) * 1000)
