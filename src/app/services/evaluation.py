"""The retrieval eval: score gold cases against retrieval and render the committed report.

The report holds ids, categories, refs and scores only. Segment and answer text never
enters it (ADR 0001: no government text in git).
"""

from collections.abc import Awaitable, Callable, Sequence

from app.domain.gold import CaseResult, EvalRun, GoldCase, retrieval_hit
from app.domain.retrieval import Retrieval

TOP_K = 5


async def evaluate_retrieval(
    cases: Sequence[GoldCase], retrieve_fn: Callable[[str], Awaitable[Retrieval]]
) -> list[CaseResult]:
    """Retrieve for each case's question, in order, and score it against its expected refs."""
    results = []
    for case in cases:
        refs = (await retrieve_fn(case.question)).refs
        results.append(CaseResult(case, tuple(refs), retrieval_hit(case, refs, k=TOP_K)))
    return results


def results_table(run: EvalRun) -> str:
    """The summary table: hit rate, cases scored, corpus date and when the run started."""
    scored = run.scored
    hits = sum(result.hit for result in scored)
    return "\n".join(
        [
            "| metric | value |",
            "| --- | --- |",
            f"| retrieval hit rate (top {TOP_K}) | {run.hit_rate:.0%} ({hits} of {len(scored)}) |",
            f"| corpus as of | {run.corpus_as_of or 'unknown'} |",
            f"| run at | {run.started_at:%Y-%m-%d %H:%M} UTC |",
        ]
    )


def render_report(run: EvalRun) -> str:
    """Markdown: the summary, the settings, then one row per case. Refs and scores only."""
    lines = ["# Retrieval eval", "", results_table(run), "", "## Settings", ""]
    lines += [f"- {name}: {value}" for name, value in run.settings.items()]
    lines += ["", "## Cases", ""]
    lines += ["| case | category | expect | hit | expected refs | top 5 retrieved |"]
    lines += ["| --- | --- | --- | --- | --- | --- |"]
    for result in run.results:
        case = result.case
        hit = ("yes" if result.hit else "no") if case.refs else "n/a"
        lines.append(
            f"| {case.id} | {case.category.value} | {case.expect.value} | {hit} | "
            f"{_refs(case.refs)} | {_refs(result.retrieved_refs[:TOP_K])} |"
        )
    return "\n".join(lines) + "\n"


def _refs(refs: Sequence[str]) -> str:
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
