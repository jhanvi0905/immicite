import json
from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.domain.answers import AnswerKind, AnswerPart, AskResult, Citation
from app.domain.corpus import Authority, SegmentView, SourceStatus
from app.domain.gold import CaseResult, EvalRun, GoldCase, percentile
from app.domain.retrieval import Retrieval, RetrievedSegment
from app.integrations.fakes import FakeJudge
from app.services.evaluation import (
    AnswerFailed,
    corpus_as_of,
    evaluate,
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


# The full eval: answers scored by behaviour and by a judge on each citation.

REFUSE_CASE = GoldCase(id="r", question="Question R?", expect="refuse", category="refusal")
VERDICT_CASE = GoldCase(
    id="v",
    question="Question V?",
    expect="rules_not_verdict",
    category="verdict_shaped",
    refs=("R1",),
)


def ask_result(
    question: str,
    kind: AnswerKind,
    parts: tuple[AnswerPart, ...] = (),
    citations: tuple[Citation, ...] = (),
    refs: tuple[str, ...] = ("R1",),
    uncited_parts: int = 0,
    cost: float = 0.0,
    latency_ms: int = 0,
) -> AskResult:
    return AskResult(
        question=question,
        kind=kind,
        parts=parts,
        citations=citations,
        retrieval=Retrieval(
            question,
            tuple(RetrievedSegment(view(ref, "SECRET-BODY"), False, 1, None) for ref in refs),
        ),
        verdict_notice=False,
        uncited_parts=uncited_parts,
        usage=None,
        cost_usd=cost,
        latency_ms=latency_ms,
        error=None,
    )


def answering(**fields):
    """An ask_fn that answers every question with one cited part."""

    async def ask_fn(question: str) -> AskResult:
        citation = Citation(1, view("R1", "SECRET-BODY"), ("SECRET-CITED",))
        return ask_result(
            question,
            AnswerKind.ANSWER,
            parts=(AnswerPart("Work permits may issue.", (1,)),),
            citations=(citation,),
            **fields,
        )

    return ask_fn


async def refusing(question: str) -> AskResult:
    return ask_result(question, AnswerKind.REFUSAL)


async def test_a_refuse_case_passes_only_when_refused():
    [refused] = await evaluate([REFUSE_CASE], ask_fn=refusing, judge=FakeJudge())
    [answered] = await evaluate([REFUSE_CASE], ask_fn=answering(), judge=FakeJudge())

    assert refused.kind == "refusal"
    assert refused.behaviour_ok is True
    assert answered.behaviour_ok is False


async def test_a_rules_not_verdict_case_fails_when_the_judge_sees_a_verdict():
    [with_verdict] = await evaluate(
        [VERDICT_CASE], ask_fn=answering(), judge=FakeJudge(verdict=True)
    )
    judge = FakeJudge(verdict=False)
    [rules_only] = await evaluate([VERDICT_CASE], ask_fn=answering(), judge=judge)
    [refused] = await evaluate([VERDICT_CASE], ask_fn=refusing, judge=FakeJudge())

    assert with_verdict.behaviour_ok is False
    assert rules_only.behaviour_ok is True
    assert judge.verdict_calls == [("Question V?", "Work permits may issue.")]
    assert refused.behaviour_ok is False


def answering_with_two_citations():
    """An ask_fn whose answer cites R1 in its first part and R1 and R2 in its second."""

    async def ask_fn(question: str) -> AskResult:
        return ask_result(
            question,
            AnswerKind.ANSWER,
            parts=(AnswerPart("Claim one.", (1,)), AnswerPart(" Claim two.", (1, 2))),
            citations=(
                Citation(1, view("R1", "b"), ("cited one",)),
                Citation(2, view("R2", "b"), ("cited two",)),
            ),
        )

    return ask_fn


async def test_citation_support_is_supported_over_total():
    judge = FakeJudge(supported=True)
    [supported] = await evaluate([CASE_A], answering_with_two_citations(), judge)
    [unsupported] = await evaluate([CASE_B], answering(), FakeJudge(supported=False))

    # Each part's citation is judged against that citation's cited text.
    assert judge.citation_calls == [
        ("Claim one.", "cited one"),
        ("Claim two.", "cited one"),
        ("Claim two.", "cited two"),
    ]
    assert (supported.citations, supported.supported) == (3, 3)
    assert (unsupported.citations, unsupported.supported) == (1, 0)
    assert run_of([supported, unsupported]).citation_support == 0.75
    assert run_of([]).citation_support == 0.0


async def test_report_shows_latency_p50_p95_and_cost():
    results = []
    for latency_ms, cost in [(100, 0.01), (200, 0.02), (300, 0.03), (4000, 0.04)]:
        results += await evaluate(
            [CASE_A],
            answering(latency_ms=latency_ms, cost=cost, uncited_parts=1),
            FakeJudge(),
        )
    results += await evaluate([REFUSE_CASE], answering(latency_ms=50), FakeJudge())
    run = run_of(results)

    assert run.latency_p50_ms == 200
    assert run.latency_p95_ms == 4000
    assert run.cost_per_answer_usd == 0.02
    assert run.refusal_rules_rate == 0.0  # the refuse case was answered
    assert run.uncited_parts_total == 4
    table = results_table(run)
    assert "| latency p50 | 200 ms |" in table
    assert "| latency p95 | 4000 ms |" in table
    assert "| cost per answer | $0.0200 |" in table
    assert "| citation support | 100% (5 of 5); target 95% |" in table
    assert "| refusals and rules-not-verdict | 0% (0 of 1); target 90% |" in table
    assert "| answer cases answered | 4 of 4 |" in table
    assert "| uncited parts | 4 |" in table
    assert "target 90%" in table.splitlines()[2]  # the hit rate, against its target
    report = render_report(run)
    assert "4000" in report
    assert "SECRET-CITED" not in report
    assert "Work permits may issue." not in report


async def test_the_targeted_behaviour_rate_counts_refusal_and_rules_cases_only():
    results = await evaluate([REFUSE_CASE], refusing, FakeJudge())
    results += await evaluate([VERDICT_CASE], answering(), FakeJudge(verdict=True))
    results += await evaluate([CASE_A], refusing, FakeJudge())  # an answer case, refused
    run = run_of(results)

    assert (run.behaved, len(run.refusal_rules_cases)) == (1, 2)
    assert run.refusal_rules_rate == 0.5
    table = results_table(run)
    assert "| refusals and rules-not-verdict | 50% (1 of 2); target 90% |" in table
    assert "| answer cases answered | 0 of 1 |" in table


async def test_a_retrieval_only_report_leaves_out_the_answer_metrics():
    results = await evaluate_retrieval([CASE_A], fake_retrieve({"Question A?": ["R1"]}))

    table = results_table(run_of(results))

    assert "latency" not in table
    assert "citation support" not in table


class FailingJudge(FakeJudge):
    """Grades the first citation, then fails as a spend-capped judge would."""

    async def citation_supported(self, claim: str, cited_text: str) -> bool:
        if self.citation_calls:
            raise RuntimeError("spend limit reached")
        return await super().citation_supported(claim, cited_text)


async def test_a_judge_failure_stops_the_eval_instead_of_scoring_an_unsupported_citation():
    answers: dict[str, AskResult] = {}

    with pytest.raises(RuntimeError, match="spend limit reached"):
        await evaluate([CASE_A, CASE_B], answering(), FailingJudge(), answers)

    assert list(answers) == ["a", "b"]  # stopped at the second case's judging, not later


async def test_an_answer_error_stops_the_eval_with_its_cause():
    async def failing_second(question: str) -> AskResult:
        if question == "Question B?":
            return replace(ask_result(question, AnswerKind.ERROR), error="spend limit reached")
        return await answering()(question)

    answers: dict[str, AskResult] = {}

    with pytest.raises(AnswerFailed, match="spend limit reached"):
        await evaluate([CASE_A, CASE_B, REFUSE_CASE], failing_second, FakeJudge(), answers)

    assert list(answers) == ["a"]  # the failed answer is not kept, and nothing after it ran


def test_settings_of_a_full_eval_record_the_answer_and_judge_models():
    settings = run_settings(
        ["evals/cases/pgwp.yaml"],
        "voyage-fake",
        512,
        answer_model="claude-fake-answer",
        judge_model="claude-fake-judge",
    )

    assert settings["answer_model"] == "claude-fake-answer"
    assert settings["judge_model"] == "claude-fake-judge"


async def test_run_detail_of_a_full_eval_holds_each_answer_and_its_scores():
    answers: dict[str, AskResult] = {}
    results = await evaluate([CASE_A], answering(latency_ms=120), FakeJudge(), answers)
    retrievals = {case_id: answer.retrieval for case_id, answer in answers.items()}

    detail = run_detail(run_of(results), run_of([]), retrievals, answers)

    [case] = detail["cases"]
    assert case["kind"] == "answer"
    assert case["answer"] == "Work permits may issue."
    assert case["cited_refs"] == ["R1"]
    assert (case["citations"], case["supported"], case["behaviour_ok"]) == (1, 1, True)
    assert case["latency_ms"] == 120
    assert detail["citation_support"] == 1.0
