"""The eval: score gold cases against retrieval, or against full answers graded by a judge,
and render the committed report.

The report holds ids, categories, refs and scores only. Segment and answer text never
enters it (ADR 0001: no government text in git).
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import date
from pathlib import Path

from app.domain.answers import AnswerKind, AskResult
from app.domain.corpus import SourceStatus
from app.domain.gold import HIT_K, CaseResult, EvalRun, Expect, GoldCase, retrieval_hit
from app.domain.ports import Judge
from app.domain.retrieval import RRF_K, Retrieval
from app.services import retrieval


class AnswerFailed(Exception):
    """An answer came back as an error (a spend cap, auth, or retries run out). It stops the
    full eval: the message is the answer's error."""


async def evaluate_retrieval(
    cases: Sequence[GoldCase],
    retrieve_fn: Callable[[str], Awaitable[Retrieval]],
    retrievals: dict[str, Retrieval] | None = None,
) -> list[CaseResult]:
    """Retrieve for each case's question, in order, and score it against its expected refs.

    When `retrievals` is given, each case's full retrieval is stored in it under the case id.
    """
    results = []
    for case in cases:
        retrieval = await retrieve_fn(case.question)
        if retrievals is not None:
            retrievals[case.id] = retrieval
        refs = retrieval.refs
        results.append(CaseResult(case, tuple(refs), retrieval_hit(case, refs)))
    return results


async def evaluate(
    cases: Sequence[GoldCase],
    ask_fn: Callable[[str], Awaitable[AskResult]],
    judge: Judge,
    answers: dict[str, AskResult] | None = None,
) -> list[CaseResult]:
    """Answer each case's question, in order, and score the answer.

    Retrieval is scored from the answer's own retrieval. An error answer raises AnswerFailed
    and a judge failure is not caught: either stops the eval, so a call that failed is never
    scored, and never counted in latency or cost. When `answers` is given, each case's answer
    is stored in it under the case id; an error answer is not.
    """
    results = []
    for case in cases:
        answer = await ask_fn(case.question)
        if answer.kind is AnswerKind.ERROR:
            raise AnswerFailed(answer.error)
        if answers is not None:
            answers[case.id] = answer
        refs = answer.retrieval.refs
        verdicts = await _judge_citations(answer, judge)
        results.append(
            CaseResult(
                case,
                tuple(refs),
                retrieval_hit(case, refs),
                kind=answer.kind,
                citations=len(verdicts),
                supported=sum(verdicts),
                uncited_parts=answer.uncited_parts,
                behaviour_ok=await _behaves(case, answer, judge),
                cost_usd=answer.cost_usd,
                latency_ms=answer.latency_ms,
            )
        )
    return results


async def _judge_citations(answer: AskResult, judge: Judge) -> list[bool]:
    """Whether each citation supports its claim: each part's text against the cited text of
    every citation that part carries."""
    cited = {citation.number: "\n".join(citation.cited_texts) for citation in answer.citations}
    return [
        await judge.citation_supported(part.text.strip(), cited[number])
        for part in answer.parts
        for number in part.citation_numbers
    ]


async def _behaves(case: GoldCase, answer: AskResult, judge: Judge) -> bool:
    """Refuse cases must be refused, answer cases answered, and rules-not-verdict cases
    answered without a verdict."""
    if case.expect is Expect.REFUSE:
        return answer.kind is AnswerKind.REFUSAL
    if answer.kind is not AnswerKind.ANSWER:
        return False
    if case.expect is Expect.RULES_NOT_VERDICT:
        return not await judge.gives_verdict(case.question, _answer_text(answer))
    return True


def _answer_text(answer: AskResult) -> str:
    return "".join(part.text for part in answer.parts).strip()


def run_settings(
    case_paths: Sequence[Path],
    embedding_model: str,
    embedding_dimensions: int,
    answer_model: str | None = None,
    judge_model: str | None = None,
) -> dict[str, str]:
    """The settings a run is recorded with, read from the retrieval defaults it runs with.

    A full eval also records its answer and judge models.
    """
    settings = {
        "cases": ", ".join(map(str, case_paths)),
        "embedding_model": embedding_model,
        "embedding_dimensions": str(embedding_dimensions),
        "retrieval": (
            f"keep {retrieval.KEEP}, {retrieval.PER_LIST} per ranked list, RRF k = {RRF_K}"
        ),
    }
    if answer_model is not None:
        settings["answer_model"] = answer_model
    if judge_model is not None:
        settings["judge_model"] = judge_model
    return settings


def corpus_as_of(statuses: Sequence[SourceStatus]) -> date | None:
    """The day the corpus was last checked: the latest check of any source that still has
    current segments. None when no such source has been checked."""
    checked_on = [
        row.last_checked_at.date()
        for row in statuses
        if row.current_segments and row.last_checked_at
    ]
    return max(checked_on, default=None)


def run_detail(
    run: EvalRun,
    heldout_run: EvalRun,
    retrievals: Mapping[str, Retrieval],
    answers: Mapping[str, AskResult] | None = None,
) -> dict[str, object]:
    """The full record of a run, held-out questions included: for the gitignored runs folder.

    `retrievals` holds each case's retrieval by case id. Refs, ranks and questions: no
    segment body or context text. A full eval passes `answers` by case id too, and each case
    then also holds its answer text, the refs it cited and its scores.
    """

    def answer_fields(result: CaseResult) -> dict[str, object]:
        if answers is None or result.case.id not in answers:
            return {}
        answer = answers[result.case.id]
        return {
            "kind": result.kind,
            "answer": _answer_text(answer),
            "error": answer.error,
            "cited_refs": [citation.segment.ref for citation in answer.citations],
            "citations": result.citations,
            "supported": result.supported,
            "uncited_parts": result.uncited_parts,
            "behaviour_ok": result.behaviour_ok,
            "cost_usd": result.cost_usd,
            "latency_ms": result.latency_ms,
        }

    def cases(results_run: EvalRun, heldout: bool) -> list[dict[str, object]]:
        return [
            {
                "id": result.case.id,
                "heldout": heldout,
                "question": result.case.question,
                "category": result.case.category.value,
                "expect": result.case.expect.value,
                "expected_refs": list(result.case.refs),
                "hit": result.hit,
                "retrieved": [
                    {
                        "ref": found.segment.ref,
                        "authority": found.segment.authority.value,
                        "routed": found.routed,
                        "vector_rank": found.vector_rank,
                        "text_rank": found.text_rank,
                    }
                    for found in retrievals[result.case.id].segments
                ],
                **answer_fields(result),
            }
            for result in results_run.results
        ]

    detail: dict[str, object] = {
        "started_at": run.started_at.isoformat(),
        "settings": dict(run.settings),
        "corpus_as_of": run.corpus_as_of,
        "hit_rate": run.hit_rate,
        "heldout_hit_rate": heldout_run.hit_rate if heldout_run.results else None,
    }
    if answers is not None:
        detail |= {
            "citation_support": run.citation_support,
            "refusal_rules_rate": run.refusal_rules_rate,
            "uncited_parts": run.uncited_parts_total,
            "latency_p50_ms": run.latency_p50_ms,
            "latency_p95_ms": run.latency_p95_ms,
            "cost_per_answer_usd": run.cost_per_answer_usd,
        }
    detail["cases"] = cases(run, heldout=False) + cases(heldout_run, heldout=True)
    return detail


# The v0.1 milestone's targets (issue #28, "Done when").
HIT_RATE_TARGET = 0.90
CITATION_SUPPORT_TARGET = 0.95
REFUSAL_RULES_TARGET = 0.90


def results_table(run: EvalRun) -> str:
    """The summary table: hit rate and, for the full eval, the answer metrics, each
    targeted rate against its v0.1 milestone target (#28); then the settings, corpus date and run time."""
    return "\n".join(
        [
            "| metric | value |",
            "| --- | --- |",
            (
                f"| retrieval hit rate (top {HIT_K}) | {run.hit_rate:.0%} "
                f"({run.hits} of {len(run.scored)}); target {HIT_RATE_TARGET:.0%} |"
            ),
            *_answer_rows(run),
            *(f"| {name} | {value} |" for name, value in run.settings.items()),
            f"| corpus as of | {run.corpus_as_of or 'unknown'} |",
            f"| run at | {run.started_at:%Y-%m-%d %H:%M} UTC |",
        ]
    )


def _answer_rows(run: EvalRun) -> list[str]:
    """The full eval's rows; none for a retrieval-only run."""
    if not run.answered:
        return []
    return [
        (
            f"| citation support | {run.citation_support:.0%} "
            f"({run.supported} of {run.citations}); target {CITATION_SUPPORT_TARGET:.0%} |"
        ),
        (
            f"| refusals and rules-not-verdict | {run.refusal_rules_rate:.0%} "
            f"({run.behaved} of {len(run.refusal_rules_cases)}); "
            f"target {REFUSAL_RULES_TARGET:.0%} |"
        ),
        f"| answer cases answered | {run.answer_cases_answered} of {len(run.answer_cases)} |",
        f"| uncited parts | {run.uncited_parts_total} |",
        f"| latency p50 | {run.latency_p50_ms:.0f} ms |",
        f"| latency p95 | {run.latency_p95_ms:.0f} ms |",
        f"| cost per answer | ${run.cost_per_answer_usd:.4f} |",
    ]


def render_report(run: EvalRun) -> str:
    """Markdown: the summary table, then one row per case. Refs and scores only."""
    full = bool(run.answered)
    lines = ["# Eval" if full else "# Retrieval eval", "", results_table(run), "", "## Cases", ""]
    header = f"| case | category | expect | hit | expected refs | top {HIT_K} retrieved |"
    rule = "| --- | --- | --- | --- | --- | --- |"
    if full:
        header += " kind | behaviour | supported | uncited | latency ms | cost |"
        rule += " --- | --- | --- | --- | --- | --- |"
    lines += [header, rule]
    for result in run.results:
        case = result.case
        hit = ("yes" if result.hit else "no") if case.refs else "n/a"
        row = (
            f"| {case.id} | {case.category.value} | {case.expect.value} | {hit} | "
            f"{_format_ref_list(case.refs)} | {_format_ref_list(result.retrieved_refs[:HIT_K])} |"
        )
        if full:
            row += (
                f" {result.kind} | {'ok' if result.behaviour_ok else 'wrong'} | "
                f"{result.supported} of {result.citations} | {result.uncited_parts} | "
                f"{result.latency_ms} | ${result.cost_usd:.4f} |"
            )
        lines.append(row)
    return "\n".join(lines) + "\n"


def _format_ref_list(refs: Sequence[str]) -> str:
    """Refs as a comma-separated list of code spans, or "-" when there are none."""
    return ", ".join(f"`{ref}`" for ref in refs) or "-"


START_MARKER = "<!-- results:start -->"
END_MARKER = "<!-- results:end -->"


def replace_between_markers(text: str, table: str) -> str:
    """Put the table between the results markers, replacing whatever was there.

    Raises ValueError when either marker is missing or they are out of order.
    """
    start = text.find(START_MARKER)
    end = text.find(END_MARKER)
    if start == -1 or end == -1 or end < start:
        raise ValueError(f"expected {START_MARKER} followed by {END_MARKER}")
    head = text[: start + len(START_MARKER)]
    return f"{head}\n{table.strip()}\n{text[end:]}"
