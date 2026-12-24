from datetime import date
from uuid import uuid4

from app.cli import VERDICT_NOTICE, format_answer, main
from app.domain.answers import AnswerKind, AnswerPart, AskResult, Citation
from app.domain.corpus import Authority, SegmentView
from app.domain.retrieval import Retrieval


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
            " · amended 2026-11-30"
        ),
        "    https://laws.example.test/R205",
        "",
        VERDICT_NOTICE,
    ]
