import json
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.domain.corpus import Authority, SegmentView, SourceStatus
from app.domain.gold import CaseResult, EvalRun, GoldCase, percentile
from app.domain.retrieval import Retrieval, RetrievedSegment
from app.services.evaluation import (
    corpus_as_of,
    evaluate_retrieval,
    render_report,
    replace_between_markers,
    results_table,
    run_detail,
    run_settings,
)

# Made-up cases for testing the scorer; not gold cases.
CASE_A = GoldCase(
    id="a", question="Question A?", expect="answer", category="simple_fact", refs=("R1",)
)
CASE_B = GoldCase(
    id="b", question="Question B?", expect="answer", category="simple_fact", refs=("R2", "R3")
)


def view(ref: str, body: str) -> SegmentView:
    return SegmentView(
        id=uuid4(),
        ref=ref,
        source_slug="regs",
        source_title="Regulations",
        authority=Authority.REGULATIONS,
        url="https://example.test/regs",
        heading_path=("Part 1",),
        context="SECRET-CONTEXT",
        body=body,
        last_amended_on=None,
        captured_on=date(2026, 12, 1),
    )


def fake_retrieve(refs_by_question: dict[str, list[str]]):
    async def retrieve_fn(question: str) -> Retrieval:
        return Retrieval(
            question=question,
            segments=tuple(
                RetrievedSegment(view(ref, "SECRET-BODY"), False, 1, None)
                for ref in refs_by_question[question]
            ),
        )

    return retrieve_fn


def run_of(results: list[CaseResult]) -> EvalRun:
    return EvalRun(
        results=tuple(results),
        started_at=datetime(2026, 12, 25, tzinfo=UTC),
        settings={"embedding_model": "fake"},
        corpus_as_of=date(2026, 12, 1),
    )


async def test_report_contains_no_segment_text():
    results = await evaluate_retrieval(
        [CASE_A, CASE_B],
        fake_retrieve({"Question A?": ["R1", "R9"], "Question B?": ["R2"]}),
    )

    report = render_report(run_of(results))

    assert "SECRET-BODY" not in report
    assert "SECRET-CONTEXT" not in report
    assert "R9" in report


async def test_hit_rate_counts_cases_with_every_ref_found():
    # A finds its one ref; B finds R2 but not R3, so only A is a hit.
    results = await evaluate_retrieval(
        [CASE_A, CASE_B],
        fake_retrieve({"Question A?": ["R9", "R1"], "Question B?": ["R2", "R8"]}),
    )

    assert [r.hit for r in results] == [True, False]
    assert run_of(results).hits == 1
    assert run_of(results).hit_rate == 0.5
    assert run_of([]).hit_rate == 0.0


async def test_hit_rate_leaves_out_cases_with_no_refs():
    refusal = GoldCase(id="r", question="Question R?", expect="refuse", category="refusal")
    results = await evaluate_retrieval(
        [CASE_A, refusal], fake_retrieve({"Question A?": ["R9"], "Question R?": []})
    )

    assert run_of(results).hit_rate == 0.0


def test_percentile_nearest_rank():
    assert percentile([1, 2, 3, 4], 0.5) == 2
    assert percentile([4, 1, 3, 2], 0.95) == 4
    assert percentile([], 0.5) == 0.0


@pytest.mark.parametrize(
    "text",
    [
        "# README\n",
        "<!-- results:start -->\nonly the start\n",
        "only the end\n<!-- results:end -->\n",
        "<!-- results:end -->\nreversed\n<!-- results:start -->\n",
    ],
)
def test_markers_are_required(text):
    with pytest.raises(ValueError, match="results:"):
        replace_between_markers(text, "| table |")


def test_markers_are_replaced_once():
    readme = (
        "# README\n\n## Results\n<!-- results:start -->\nold table\n<!-- results:end -->\n\nAfter\n"
    )

    once = replace_between_markers(readme, "| new |")
    twice = replace_between_markers(once, "| newer |")

    assert once == (
        "# README\n\n## Results\n<!-- results:start -->\n| new |\n<!-- results:end -->\n\nAfter\n"
    )
    assert twice == once.replace("| new |", "| newer |")


async def test_report_and_table_show_hit_rate_settings_and_corpus_date():
    results = await evaluate_retrieval(
        [CASE_A, CASE_B],
        fake_retrieve({"Question A?": ["R1"], "Question B?": ["R2"]}),
    )
    run = run_of(results)

    for text in (render_report(run), results_table(run)):
        assert "50%" in text
        assert "1 of 2" in text
        assert "2026-12-01" in text
    assert "embedding_model" in render_report(run)
    assert "Question A?" not in results_table(run)


async def test_table_shows_the_model_and_retrieval_settings():
    run = EvalRun(
        results=(),
        started_at=datetime(2026, 12, 25, tzinfo=UTC),
        settings={"embedding_model": "voyage-fake", "retrieval": "keep 8"},
        corpus_as_of=None,
    )

    table = results_table(run)

    assert "| embedding_model | voyage-fake |" in table
    assert "| retrieval | keep 8 |" in table


def test_settings_record_the_retrieval_defaults():
    settings = run_settings(["evals/cases/pgwp.yaml"], "voyage-fake", 512)

    assert settings == {
        "cases": "evals/cases/pgwp.yaml",
        "embedding_model": "voyage-fake",
        "embedding_dimensions": "512",
        "retrieval": "keep 8, 30 per ranked list, RRF k = 60",
    }


def status(slug: str, current_segments: int, last_checked_at: datetime | None) -> SourceStatus:
    return SourceStatus(
        slug=slug,
        authority="regulations",
        versions=1,
        current_segments=current_segments,
        unembedded_segments=0,
        truncated_segments=0,
        published_on=None,
        last_checked_at=last_checked_at,
    )


def test_corpus_date_is_the_latest_check_of_a_source_with_segments():
    statuses = [
        status("a", 10, datetime(2026, 12, 1, 9, tzinfo=UTC)),
        status("b", 5, datetime(2026, 12, 3, 9, tzinfo=UTC)),
        status("retired", 0, datetime(2026, 12, 20, 9, tzinfo=UTC)),
        status("never-checked", 3, None),
    ]

    assert corpus_as_of(statuses) == date(2026, 12, 3)
    assert corpus_as_of([status("never-checked", 3, None)]) is None
    assert corpus_as_of([]) is None


def retrieve_in_turn(*ref_lists: list[str]):
    """A fake that answers each call with the next ref list, whatever the question."""
    answers = iter(ref_lists)

    async def retrieve_fn(question: str) -> Retrieval:
        return Retrieval(
            question=question,
            segments=tuple(
                RetrievedSegment(view(ref, "SECRET-BODY"), False, 1, None) for ref in next(answers)
            ),
        )

    return retrieve_fn


async def test_retrievals_are_kept_per_case_even_when_questions_repeat():
    twin = GoldCase(
        id="a-twin", question="Question A?", expect="answer", category="simple_fact", refs=("R1",)
    )
    retrievals: dict[str, Retrieval] = {}

    await evaluate_retrieval([CASE_A, twin], retrieve_in_turn(["R1"], ["R7"]), retrievals)

    assert [s.segment.ref for s in retrievals["a"].segments] == ["R1"]
    assert [s.segment.ref for s in retrievals["a-twin"].segments] == ["R7"]


async def test_run_detail_holds_each_case_and_no_segment_text():
    heldout = GoldCase(
        id="h",
        question="Held-out question?",
        expect="answer",
        category="simple_fact",
        refs=("R5",),
    )
    retrievals: dict[str, Retrieval] = {}
    published = await evaluate_retrieval(
        [CASE_A], fake_retrieve({"Question A?": ["R1"]}), retrievals
    )
    held = await evaluate_retrieval(
        [heldout], fake_retrieve({"Held-out question?": ["R6"]}), retrievals
    )

    detail = run_detail(run_of(published), run_of(held), retrievals)
    text = json.dumps(detail, default=str)

    assert "SECRET-BODY" not in text
    assert "SECRET-CONTEXT" not in text
    assert detail["hit_rate"] == 1.0
    assert detail["heldout_hit_rate"] == 0.0
    by_id = {case["id"]: case for case in detail["cases"]}
    assert by_id["h"]["heldout"] is True
    assert by_id["h"]["question"] == "Held-out question?"
    assert [found["ref"] for found in by_id["a"]["retrieved"]] == ["R1"]
    assert [found["ref"] for found in by_id["h"]["retrieved"]] == ["R6"]
