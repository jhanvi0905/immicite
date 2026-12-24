from dataclasses import replace
from datetime import date
from uuid import uuid4

import app.cli
from app.cli import VERDICT_NOTICE, format_answer, format_gold_report, format_ref_list, main
from app.domain.answers import AnswerKind, AnswerPart, AskResult, Citation
from app.domain.corpus import Authority, SegmentView
from app.domain.gold import GoldCase
from app.domain.retrieval import Retrieval
from app.services.gold_check import CaseCheck


def test_embed_without_a_voyage_key_exits_2(monkeypatch, capsys):
    monkeypatch.setenv("VOYAGE_API_KEY", "")
    assert main(["embed"]) == 2
    assert capsys.readouterr().err.strip() == "VOYAGE_API_KEY is not set"


def test_search_without_a_voyage_key_exits_2(monkeypatch, capsys):
    monkeypatch.setenv("VOYAGE_API_KEY", "")
    assert main(["search", "work permit"]) == 2
    assert capsys.readouterr().err.strip() == "VOYAGE_API_KEY is not set"


def test_ask_with_an_empty_question_exits_2(capsys):
    assert main(["ask", "   "]) == 2
    assert capsys.readouterr().err.strip() == "the question is empty"


def test_ask_with_a_question_over_2000_characters_exits_2(capsys):
    assert main(["ask", "x" * 2001]) == 2
    assert capsys.readouterr().err.strip() == "the question is over 2,000 characters"


def test_an_answer_prints_markers_then_citations_then_the_notice():
    segment = SegmentView(
        id=uuid4(),
        ref="R205(c)",
        source_slug="irpr",
        source_title="Immigration and Refugee Protection Regulations",
        authority=Authority.REGULATIONS,
        url="https://laws.example.test/R205",
        heading_path=(),
        context="",
        body="is designated by the Minister",
        last_amended_on=date(2026, 11, 30),
        captured_on=date(2026, 12, 1),
    )
    result = AskResult(
        question="do I qualify?",
        kind=AnswerKind.ANSWER,
        parts=(AnswerPart("Designated work qualifies.", (1,)), AnswerPart(" That is all.", ())),
        citations=(Citation(1, segment, ("is designated",)),),
        retrieval=Retrieval("do I qualify?", ()),
        verdict_notice=True,
        uncited_parts=0,
        usage=None,
        cost_usd=0.0,
        latency_ms=5,
        error=None,
    )

    assert format_answer(result).splitlines() == [
        "Designated work qualifies.[1] That is all.",
        "",
        (
            "[1] R205(c) · Regulations · Immigration and Refugee Protection Regulations"
            " · as of 2026-11-30"
        ),
        "    https://laws.example.test/R205",
        "",
        VERDICT_NOTICE,
    ]


def view(ref, body, slug="irpr", title="Regulations", authority=Authority.REGULATIONS):
    return SegmentView(
        id=uuid4(),
        ref=ref,
        source_slug=slug,
        source_title=title,
        authority=authority,
        url=f"https://laws.example.test/{ref}",
        heading_path=("Part 11", "Work Permits"),
        context="",
        body=body,
        last_amended_on=None,
        captured_on=date(2026, 12, 1),
    )


def test_the_ref_list_groups_refs_by_source_with_the_start_of_each_text():
    page = "post-graduation-work-permit-program#eligibility"
    views = [
        view("R205", ""),
        view("R205(c)", "is designated by the Minister\n  as being work that " + "x" * 80),
        view(page, "Graduates may apply.", "pgwp", "PGWP", Authority.OFFICER_INSTRUCTIONS),
    ]

    assert format_ref_list(views).splitlines() == [
        "# Regulations · Regulations · irpr",
        "R205",
        "R205(c)  is designated by the Minister as being work that " + "x" * 31 + "…",
        "",
        "# PGWP · Officer instructions · pgwp",
        f"{page}  Graduates may apply.",
    ]


def test_the_gold_report_counts_the_mix_and_shows_each_case_beside_its_ref_texts():
    expiry = GoldCase(
        id="expiry",
        question="When do permits expire?",
        expect="answer",
        category="simple_fact",
        refs=("R205(c)", "R999"),
    )
    health = GoldCase(id="health", question="Who covers me?", expect="refuse", category="refusal")
    checks = [
        CaseCheck(expiry, (view("R205(c)", "is designated\nby the Minister"),), ("R999",)),
        CaseCheck(health, (), ()),
    ]

    assert format_gold_report(checks, {"pgwp.yaml": 1, "heldout.yaml": 1}).splitlines() == [
        "pgwp.yaml: 1 cases",
        "heldout.yaml: 1 cases",
        "",
        "category                have  want",
        "simple_fact                1     7  <-",
        "anchored_in_law            0     4  <-",
        "spans_authority_levels     0     3  <-",
        "refusal                    1     3  <-",
        "verdict_shaped             0     3  <-",
        "",
        "## expiry · simple_fact · expect answer",
        "When do permits expire?",
        "",
        "R205(c) · Regulations · Regulations",
        "https://laws.example.test/R205(c)",
        "    is designated",
        "    by the Minister",
        "",
        "R999 · NOT FOUND",
        "",
        "## health · refusal · expect refuse",
        "Who covers me?",
        "(no refs)",
        "",
        "Refs not found: R999 (expiry)",
        "Mix differs from the target (ADR 0001).",
    ]


def test_the_gold_report_ends_with_ok_when_every_ref_is_found_and_the_mix_matches():
    mix = [
        ("simple_fact", "answer", 7),
        ("anchored_in_law", "answer", 4),
        ("spans_authority_levels", "answer", 3),
        ("refusal", "refuse", 3),
        ("verdict_shaped", "rules_not_verdict", 3),
    ]
    checks = [
        CaseCheck(
            GoldCase(
                id=f"{category}-{n}",
                question="Q?",
                expect=expect,
                category=category,
                refs=("R1",) if expect != "refuse" else (),
            ),
            (view("R1", "Text."),) if expect != "refuse" else (),
            (),
        )
        for category, expect, count in mix
        for n in range(count)
    ]

    assert format_gold_report(checks, {"pgwp.yaml": 16, "heldout.yaml": 4}).splitlines()[-1] == (
        "OK: every ref resolves and the mix matches the target."
    )


def test_gold_check_of_an_invalid_file_exits_2_and_says_why(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("questions: []\n")

    assert main(["gold-check", str(bad)]) == 2
    assert "expected a top-level `cases` list" in capsys.readouterr().err


# Made-up cases for testing the CLI; not gold cases.
CASES = """\
cases:
  - id: a
    question: Question A?
    expect: answer
    category: simple_fact
    refs: [R1]
  - id: b
    question: Question B?
    expect: answer
    category: simple_fact
    refs: [R2]
  - id: c
    question: Question C?
    expect: answer
    category: simple_fact
    refs: [R3]
"""


class FakeEngine:
    async def dispose(self) -> None:
        pass


def test_a_full_eval_that_fails_mid_run_exits_1_and_writes_nothing(monkeypatch, tmp_path, capsys):
    """The second answer fails (as a spend cap would): the eval stops with that cause."""
    (tmp_path / "cases.yaml").write_text(CASES)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(app.cli, "_voyage_embedder", lambda settings: object())
    monkeypatch.setattr(app.cli, "create_engine", lambda url: FakeEngine())
    monkeypatch.setattr(app.cli, "anthropic_client", lambda api_key: object())

    async def fake_ask(question, **_):
        result = AskResult(
            question=question,
            kind=AnswerKind.ANSWER,
            parts=(AnswerPart("Uncited.", ()),),
            citations=(),
            retrieval=Retrieval(question, ()),
            verdict_notice=False,
            uncited_parts=0,
            usage=None,
            cost_usd=0.0,
            latency_ms=5,
            error=None,
        )
        if question == "Question B?":
            return replace(result, kind=AnswerKind.ERROR, error="spend limit reached")
        return result

    monkeypatch.setattr(app.cli, "ask", fake_ask)

    assert main(["eval", "--cases", "cases.yaml"]) == 1

    error = capsys.readouterr().err.strip()
    assert error.endswith("eval stopped after 1 answers: spend limit reached")
    assert sorted(path.name for path in tmp_path.iterdir()) == ["cases.yaml"]
