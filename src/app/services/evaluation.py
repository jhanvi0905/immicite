"""The retrieval eval: score gold cases against retrieval and render the committed report.

The report holds ids, categories, refs and scores only. Segment and answer text never
enters it (ADR 0001: no government text in git).
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import date
from pathlib import Path

from app.domain.corpus import SourceStatus
from app.domain.gold import HIT_K, CaseResult, EvalRun, GoldCase, retrieval_hit
from app.domain.retrieval import RRF_K, Retrieval
from app.services import retrieval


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


def run_settings(
    case_paths: Sequence[Path], embedding_model: str, embedding_dimensions: int
) -> dict[str, str]:
    """The settings a run is recorded with, read from the retrieval defaults it runs with."""
    return {
        "cases": ", ".join(map(str, case_paths)),
        "embedding_model": embedding_model,
        "embedding_dimensions": str(embedding_dimensions),
        "retrieval": (
            f"keep {retrieval.KEEP}, {retrieval.PER_LIST} per ranked list, RRF k = {RRF_K}"
        ),
    }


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
    run: EvalRun, heldout_run: EvalRun, retrievals: Mapping[str, Retrieval]
) -> dict[str, object]:
    """The full record of a run, held-out questions included: for the gitignored runs folder.

    `retrievals` holds each case's retrieval by case id. Refs, ranks and questions only: no
    segment body or context text.
    """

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
            }
            for result in results_run.results
        ]

    return {
        "started_at": run.started_at.isoformat(),
        "settings": dict(run.settings),
        "corpus_as_of": run.corpus_as_of,
        "hit_rate": run.hit_rate,
        "heldout_hit_rate": heldout_run.hit_rate if heldout_run.results else None,
        "cases": cases(run, heldout=False) + cases(heldout_run, heldout=True),
    }


def results_table(run: EvalRun) -> str:
    """The summary table: hit rate, cases scored, the settings, corpus date and run time."""
    return "\n".join(
        [
            "| metric | value |",
            "| --- | --- |",
            (
                f"| retrieval hit rate (top {HIT_K}) | {run.hit_rate:.0%} "
                f"({run.hits} of {len(run.scored)}) |"
            ),
            *(f"| {name} | {value} |" for name, value in run.settings.items()),
            f"| corpus as of | {run.corpus_as_of or 'unknown'} |",
            f"| run at | {run.started_at:%Y-%m-%d %H:%M} UTC |",
        ]
    )


def render_report(run: EvalRun) -> str:
    """Markdown: the summary table, then one row per case. Refs and scores only."""
    lines = ["# Retrieval eval", "", results_table(run), "", "## Cases", ""]
    lines += [f"| case | category | expect | hit | expected refs | top {HIT_K} retrieved |"]
    lines += ["| --- | --- | --- | --- | --- | --- |"]
    for result in run.results:
        case = result.case
        hit = ("yes" if result.hit else "no") if case.refs else "n/a"
        lines.append(
            f"| {case.id} | {case.category.value} | {case.expect.value} | {hit} | "
            f"{_format_ref_list(case.refs)} | {_format_ref_list(result.retrieved_refs[:HIT_K])} |"
        )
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
