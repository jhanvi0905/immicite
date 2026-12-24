import pytest
from pydantic import ValidationError

from app.domain.gold import Expect, GoldCase, ref_matches, retrieval_hit


@pytest.mark.parametrize(
    ("expected", "retrieved"),
    [
        ("R205(c)", "R205(c)"),
        ("R205(c)", "R205(c)(ii)"),
        ("R1(1)", "R1(1)#common-law-partner"),
        ("ircc-page#who-can-apply", "ircc-page#who-can-apply/graduates"),
    ],
)
def test_a_ref_matches_itself_and_its_descendant_clauses(expected, retrieved):
    assert ref_matches(expected, retrieved)


@pytest.mark.parametrize(
    ("expected", "retrieved"),
    [
        ("R205(c)", "R205"),
        ("R205", "R2051"),
        ("R205(c)", "R205(c.1)"),
        ("ircc-page#who-can-apply", "ircc-page#who-can-apply-now"),
    ],
)
def test_a_parent_or_a_lookalike_does_not_match(expected, retrieved):
    assert not ref_matches(expected, retrieved)


def case(**fields) -> GoldCase:
    return GoldCase.model_validate(
        {"id": "pgwp-1", "question": "Q?", "expect": "answer", "category": "simple_fact"} | fields
    )


def test_a_case_that_expects_an_answer_needs_refs():
    with pytest.raises(ValidationError, match="needs at least one ref"):
        case(expect="answer", refs=[])


def test_a_case_that_expects_a_verdict_refusal_needs_refs_too():
    with pytest.raises(ValidationError, match="needs at least one ref"):
        case(expect="rules_not_verdict")


def test_a_case_that_expects_a_refusal_needs_no_refs():
    assert case(expect="refuse").expect is Expect.REFUSE


def test_a_case_keeps_its_refs_in_order():
    assert case(refs=["R205(c)", "A30(1)"]).refs == ("R205(c)", "A30(1)")


def test_a_hit_needs_every_expected_ref_matched_within_the_top_5():
    gold = case(refs=["R205(c)", "A30(1)"])

    assert retrieval_hit(gold, ["X1", "A30(1)", "X2", "X3", "R205(c)(ii)", "X4"])
    assert not retrieval_hit(gold, ["X1", "A30(1)", "X2", "X3", "X4", "R205(c)"])
    assert not retrieval_hit(gold, ["R205(c)"])


def test_k_sets_how_far_down_the_ranking_counts():
    assert retrieval_hit(case(refs=["R205(c)"]), ["X1", "R205(c)"], k=2)
    assert not retrieval_hit(case(refs=["R205(c)"]), ["X1", "R205(c)"], k=1)
