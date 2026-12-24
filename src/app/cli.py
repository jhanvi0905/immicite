"""Command-line entry point: `immicite ingest`, `embed`, `status`, `show REF`, `search`, `ask`,
`refs`, `gold-check` and `eval`.

Like main.py, this is a composition root: it wires integrations into services.
"""

import argparse
import asyncio
import json
import logging
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import voyageai
import yaml

from app.config import Settings
from app.domain.answers import AnswerKind, AskResult
from app.domain.corpus import Authority, SegmentView
from app.domain.gold import TARGET_MIX, EvalRun
from app.domain.ports import IngestAlreadyRunning
from app.domain.retrieval import Retrieval
from app.integrations.anthropic_answerer import AnthropicAnswerer, anthropic_client
from app.integrations.db.repository import (
    PostgresCorpusRepository,
    PostgresSegmentSearch,
    PostgresTraceStore,
    create_engine,
)
from app.integrations.gold_set import load_gold_set
from app.integrations.http import PoliteClient
from app.integrations.sources.manifest import load_manifest
from app.integrations.sources.reader import HttpSourceReader
from app.integrations.voyage import VoyageEmbedder
from app.services.answering import ask
from app.services.evaluation import (
    evaluate_retrieval,
    render_report,
    replace_between_markers,
    results_table,
)
from app.services.gold_check import CaseCheck, check_gold_cases
from app.services.ingest import Outcome, embed_missing, flag_truncated, ingest, retire_removed
from app.services.retrieval import retrieve


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="immicite")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest_parser = commands.add_parser("ingest", help="pull sources into the corpus")
    ingest_parser.add_argument(
        "--authority", choices=[level.value for level in Authority], help="only this level"
    )
    ingest_parser.add_argument("--source", action="append", metavar="SLUG", help="only this source")
    ingest_parser.add_argument(
        "--dry-run", action="store_true", help="fetch and parse, write nothing"
    )

    commands.add_parser(
        "embed",
        help="embed current segments that have no embedding, then flag truncated embeddings",
    )
    commands.add_parser("status", help="show what the corpus holds")
    show_parser = commands.add_parser("show", help="print the current segment with a ref")
    show_parser.add_argument("ref", metavar="REF")
    search_parser = commands.add_parser("search", help="list the segments retrieved for a question")
    search_parser.add_argument("question")
    ask_parser = commands.add_parser("ask", help="answer a question with cited segments")
    ask_parser.add_argument("question")
    refs_parser = commands.add_parser("refs", help="list every current ref with its text's start")
    refs_parser.add_argument("--source", action="append", metavar="SLUG", help="only this source")
    gold_parser = commands.add_parser(
        "gold-check", help="check every gold case's refs and the mix; print each beside its text"
    )
    gold_parser.add_argument(
        "files",
        nargs="*",
        type=Path,
        metavar="FILE",
        help=f"default: {', '.join(map(str, GOLD_FILES))}",
    )
    eval_parser = commands.add_parser(
        "eval", help="score the gold set; write the report, the README table and the run detail"
    )
    eval_parser.add_argument(
        "--cases",
        action="append",
        type=Path,
        metavar="PATH",
        help=f"published cases to score (default: {GOLD_FILES[0]})",
    )
    eval_parser.add_argument(
        "--retrieval-only",
        action="store_true",
        help="score retrieval only (the only mode until answers are scored)",
    )
    eval_parser.add_argument(
        "--include-heldout",
        action="store_true",
        help=f"also score {GOLD_FILES[1]}; its results go to the run detail only",
    )

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings()
    if args.command == "ingest":
        return asyncio.run(_ingest(settings, args.authority, args.source, args.dry_run))
    if args.command == "embed":
        return asyncio.run(_embed(settings))
    if args.command == "show":
        return asyncio.run(_show(settings, args.ref))
    if args.command == "search":
        return asyncio.run(_search(settings, args.question))
    if args.command == "ask":
        return asyncio.run(_ask(settings, args.question))
    if args.command == "refs":
        return asyncio.run(_refs(settings, args.source or ()))
    if args.command == "gold-check":
        return asyncio.run(_gold_check(settings, args.files))
    if args.command == "eval":
        return asyncio.run(_eval(settings, args.cases or [GOLD_FILES[0]], args.include_heldout))
    return asyncio.run(_status(settings))


async def _ingest(
    settings: Settings, authority: str | None, slugs: list[str] | None, dry_run: bool
) -> int:
    sources = load_manifest(settings.sources_manifest)
    unknown = set(slugs or ()) - {s.slug for s in sources}
    if unknown:
        print(f"unknown source: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    selected = [
        s
        for s in sources
        if (authority is None or s.authority == authority) and (not slugs or s.slug in slugs)
    ]
    if not selected:
        print("no sources match", file=sys.stderr)
        return 2

    engine = create_engine(settings.database_url)
    repository = PostgresCorpusRepository(engine)
    client = PoliteClient()
    retired: list[str] = []
    try:
        reader = HttpSourceReader(client, sources)
        results = await ingest(selected, reader, repository, dry_run=dry_run)
        if not dry_run:
            retired = await retire_removed(sources, repository)
    except IngestAlreadyRunning:
        print("another ingest is already running", file=sys.stderr)
        return 3
    finally:
        await client.aclose()
        await engine.dispose()

    for result in results:
        detail = result.error or f"{result.segments} segments"
        print(f"{result.outcome:<10} {detail:<14} {result.slug}")
    for slug in retired:
        print(f"{'retired':<10} {'':<14} {slug}")
    return 1 if any(r.outcome is Outcome.FAILED for r in results) else 0


def _voyage_embedder(settings: Settings) -> VoyageEmbedder | None:
    """The Voyage embedder, or None (after saying so) when VOYAGE_API_KEY is not set."""
    if not settings.voyage_api_key:
        print("VOYAGE_API_KEY is not set", file=sys.stderr)
        return None
    # Retries absorb the low rate limits of Voyage's free tier.
    client = voyageai.AsyncClient(api_key=settings.voyage_api_key, max_retries=5)
    return VoyageEmbedder(client, settings.embedding_model, settings.embedding_dimensions)


async def _embed(settings: Settings) -> int:
    embedder = _voyage_embedder(settings)
    if embedder is None:
        return 2
    engine = create_engine(settings.database_url)
    try:
        repository = PostgresCorpusRepository(engine)
        count = await embed_missing(repository, embedder)
        truncated = await flag_truncated(repository, embedder)
    finally:
        await engine.dispose()
    print(f"embedded {count} segments; {truncated} current embeddings are truncated")
    return 0


async def _status(settings: Settings) -> int:
    engine = create_engine(settings.database_url)
    try:
        rows = await PostgresCorpusRepository(engine).status()
    finally:
        await engine.dispose()
    live = [row for row in rows if row.current_segments]
    print(
        f"{'authority':<26}{'versions':>8}{'segments':>10}{'unembedded':>12}{'truncated':>11}"
        "  source"
    )
    for row in live:
        print(
            f"{row.authority:<26}{row.versions:>8}{row.current_segments:>10}"
            f"{row.unembedded_segments:>12}{row.truncated_segments:>11}  {row.slug}"
        )
    if len(live) < len(rows):
        print(f"({len(rows) - len(live)} retired sources not shown)")
    return 0


async def _show(settings: Settings, ref: str) -> int:
    engine = create_engine(settings.database_url)
    try:
        view = await PostgresSegmentSearch(engine).get_current(ref)
    finally:
        await engine.dispose()
    if view is None:
        print(f"no current segment {ref}", file=sys.stderr)
        return 1
    print(view.ref)
    print(view.source_title)
    print(f"authority: {view.authority}")
    print(f"amended:   {view.last_amended_on or 'unknown'}")
    print(f"captured:  {view.captured_on}")
    print(view.url)
    print()
    print(view.context)
    print()
    print(view.body)
    return 0


async def _search(settings: Settings, question: str) -> int:
    embedder = _voyage_embedder(settings)
    if embedder is None:
        return 2
    engine = create_engine(settings.database_url)
    try:
        retrieval = await retrieve(question, PostgresSegmentSearch(engine), embedder)
    finally:
        await engine.dispose()
    print(f"{'#':>2}  {'ref':<32}  {'authority':<26}  {'vector':>6}  {'text':>4}  routed")
    for position, found in enumerate(retrieval.segments, start=1):
        segment = found.segment
        print(
            f"{position:>2}  {segment.ref:<32}  {segment.authority:<26}  "
            f"{found.vector_rank or '-':>6}  {found.text_rank or '-':>4}  "
            f"{'yes' if found.routed else ''}"
        )
    if not retrieval.segments:
        print("no segments found", file=sys.stderr)
        return 1
    return 0


MAX_QUESTION_CHARS = 2000
VERDICT_NOTICE = (
    "Notice: immicite does not say whether a particular person qualifies. "
    "It states the rules that apply; a licensed practitioner applies them to a case."
)


async def _ask(settings: Settings, question: str) -> int:
    question = question.strip()
    if not question:
        print("the question is empty", file=sys.stderr)
        return 2
    if len(question) > MAX_QUESTION_CHARS:
        print(f"the question is over {MAX_QUESTION_CHARS:,} characters", file=sys.stderr)
        return 2
    embedder = _voyage_embedder(settings)
    if embedder is None:
        return 2
    model = AnthropicAnswerer(anthropic_client(settings.anthropic_api_key), settings.answer_model)
    engine = create_engine(settings.database_url)
    try:
        result = await ask(
            question,
            search=PostgresSegmentSearch(engine),
            embedder=embedder,
            model=model,
            prices=settings.model_prices,
            traces=PostgresTraceStore(engine),
        )
    finally:
        await engine.dispose()
    print(format_answer(result))
    return 1 if result.kind is AnswerKind.ERROR else 0


def format_answer(result: AskResult) -> str:
    """The answer with [n] markers, then the numbered citations, then any notice."""
    lines: list[str] = []
    if result.kind is AnswerKind.ERROR:
        lines.append(f"error: {result.error}")
    elif result.kind is AnswerKind.REFUSAL:
        lines.append("Refused: the retrieved segments do not support an answer.")
        said = "".join(part.text for part in result.parts).strip()
        if said:
            lines.append(said)
        lines.append(f"Searched: {', '.join(result.retrieval.refs) or 'nothing found'}")
    else:
        lines.append(
            "".join(
                part.text + "".join(f"[{n}]" for n in part.citation_numbers)
                for part in result.parts
            ).strip()
        )
        lines.append("")
        for citation in result.citations:
            lines.append(f"[{citation.number}] {citation.segment.citation_title}")
            lines.append(f"    {citation.segment.url}")
    if result.verdict_notice:
        lines.append("")
        lines.append(VERDICT_NOTICE)
    return "\n".join(lines)


async def _refs(settings: Settings, slugs: Sequence[str]) -> int:
    engine = create_engine(settings.database_url)
    try:
        views = await PostgresSegmentSearch(engine).list_current(slugs)
    finally:
        await engine.dispose()
    if not views:
        print("no current segments", file=sys.stderr)
        return 1
    print(format_ref_list(views))
    return 0


# The published cases, then the held-out ones, which exist only on the founder's machine.
GOLD_FILES = (Path("evals/cases/pgwp.yaml"), Path("evals/cases/heldout.yaml"))


async def _gold_check(settings: Settings, paths: Sequence[Path]) -> int:
    if not paths:
        paths = [GOLD_FILES[0], *(path for path in GOLD_FILES[1:] if path.exists())]
    try:
        cases = load_gold_set(paths)
        file_counts = {str(path): len(load_gold_set([path])) for path in paths}
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"invalid gold set: {error}", file=sys.stderr)
        return 2
    engine = create_engine(settings.database_url)
    try:
        checks = await check_gold_cases(cases, PostgresSegmentSearch(engine))
    finally:
        await engine.dispose()
    print(format_gold_report(checks, file_counts))
    return 1 if gold_problems(checks) else 0


RESULTS_DIR = Path("evals/results")
README = Path("README.md")
RETRIEVAL_KEEP = 8
RETRIEVAL_PER_LIST = 30


async def _eval(settings: Settings, paths: Sequence[Path], include_heldout: bool) -> int:
    heldout_path = GOLD_FILES[1]
    try:
        published = load_gold_set(paths)
        heldout = load_gold_set([heldout_path]) if include_heldout else []
        shared = {case.id for case in published} & {case.id for case in heldout}
        if shared:
            raise ValueError(f"duplicate case ids: {', '.join(sorted(shared))}")
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"invalid gold set: {error}", file=sys.stderr)
        return 2
    embedder = _voyage_embedder(settings)
    if embedder is None:
        return 2

    started_at = datetime.now(UTC)
    retrievals: dict[str, Retrieval] = {}
    engine = create_engine(settings.database_url)
    try:
        search = PostgresSegmentSearch(engine)

        async def retrieve_fn(question: str) -> Retrieval:
            retrieval = await retrieve(
                question, search, embedder, keep=RETRIEVAL_KEEP, per_list=RETRIEVAL_PER_LIST
            )
            retrievals[question] = retrieval
            return retrieval

        published_results = await evaluate_retrieval(published, retrieve_fn)
        heldout_results = await evaluate_retrieval(heldout, retrieve_fn)
        statuses = await PostgresCorpusRepository(engine).status()
    finally:
        await engine.dispose()

    checked = [
        row.last_checked_at for row in statuses if row.current_segments and row.last_checked_at
    ]
    run_settings = {
        "cases": ", ".join(map(str, paths)),
        "embedding_model": settings.embedding_model,
        "embedding_dimensions": str(settings.embedding_dimensions),
        "retrieval": f"keep {RETRIEVAL_KEEP}, {RETRIEVAL_PER_LIST} per ranked list, RRF k = 60",
    }
    run = EvalRun(
        results=tuple(published_results),
        started_at=started_at,
        settings=run_settings,
        corpus_as_of=max(checked).date() if checked else None,
    )
    heldout_run = EvalRun(tuple(heldout_results), started_at, run_settings, run.corpus_as_of)

    try:
        readme = replace_between_markers(README.read_text(), results_table(run))
    except ValueError as error:
        print(f"{README}: {error}", file=sys.stderr)
        return 2
    README.write_text(readme)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "latest.md").write_text(render_report(run))
    runs_dir = RESULTS_DIR / "runs"
    runs_dir.mkdir(exist_ok=True)
    detail_path = runs_dir / f"{started_at:%Y%m%dT%H%M%SZ}.json"
    detail_path.write_text(
        json.dumps(run_detail(run, heldout_run, retrievals), indent=2, default=str) + "\n"
    )

    print(results_table(run))
    if include_heldout:
        print(f"held-out hit rate: {heldout_run.hit_rate:.0%} of {len(heldout_run.scored)} cases")
    print(f"wrote {RESULTS_DIR / 'latest.md'}, {README} and {detail_path}")
    return 0


def run_detail(
    run: EvalRun, heldout_run: EvalRun, retrievals: Mapping[str, Retrieval]
) -> dict[str, object]:
    """The full record of a run, held-out questions included: for the gitignored runs folder."""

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
                    for found in retrievals[result.case.question].segments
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


SNIPPET_CHARS = 80


def format_ref_list(views: Sequence[SegmentView]) -> str:
    """Every ref with the start of its text, under a heading for each source."""
    lines: list[str] = []
    source = None
    for view in views:
        if view.source_slug != source:
            if source is not None:
                lines.append("")
            source = view.source_slug
            lines.append(f"# {view.source_title} · {view.authority.label} · {view.source_slug}")
        text = " ".join(view.body.split())
        if len(text) > SNIPPET_CHARS:
            text = text[:SNIPPET_CHARS] + "…"
        lines.append(f"{view.ref}  {text}" if text else view.ref)
    return "\n".join(lines)


def gold_problems(checks: Sequence[CaseCheck]) -> list[str]:
    """What stops the gold set passing: refs that resolve to nothing, and a mix off target."""
    missing = [f"{ref} ({check.case.id})" for check in checks for ref in check.missing]
    problems = []
    if missing:
        problems.append(f"Refs not found: {', '.join(missing)}")
    counts = Counter(check.case.category for check in checks)
    if any(counts[category] != want for category, want in TARGET_MIX.items()):
        problems.append("Mix differs from the target (ADR 0001).")
    return problems


def format_gold_report(checks: Sequence[CaseCheck], file_counts: Mapping[str, int]) -> str:
    """Cases per file, the mix against its target, then each case beside its refs' text."""
    lines = [f"{name}: {count} cases" for name, count in file_counts.items()]
    counts = Counter(check.case.category for check in checks)
    lines += ["", f"{'category':<24}{'have':>4}{'want':>6}"]
    for category, want in TARGET_MIX.items():
        have = counts[category]
        flag = "  <-" if have != want else ""
        lines.append(f"{category.value:<24}{have:>4}{want:>6}{flag}")
    for check in checks:
        case = check.case
        lines += ["", f"## {case.id} · {case.category.value} · expect {case.expect.value}"]
        lines.append(case.question)
        if not case.refs:
            lines.append("(no refs)")
        found = {segment.ref: segment for segment in check.segments}
        for ref in case.refs:
            lines.append("")
            segment = found.get(ref)
            if segment is None:
                lines.append(f"{ref} · NOT FOUND")
                continue
            lines.append(f"{ref} · {segment.authority.label} · {segment.source_title}")
            lines.append(segment.url)
            lines += [f"    {line}" for line in segment.body.splitlines()]
    lines.append("")
    lines += gold_problems(checks) or ["OK: every ref resolves and the mix matches the target."]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
