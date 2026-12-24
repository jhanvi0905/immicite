import pytest

from app.domain.answers import Usage, cost_usd, is_verdict_shaped

PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}


@pytest.mark.parametrize(
    "question",
    [
        "I did a 7-month program, do I qualify for a PGWP?",
        "Am I eligible for a post-graduation work permit?",
        "Can I get a PGWP after a 6 month course?",
        "can I apply for a PGWP from outside Canada?",
        "Will I be approved if my program was online?",
        "Would I qualify for a work permit?",
    ],
)
def test_first_person_eligibility_questions_are_verdict_shaped(question):
    assert is_verdict_shaped(question)


@pytest.mark.parametrize(
    "question",
    [
        "What is the minimum program length for a PGWP?",
        "Who is eligible for a PGWP?",
        "What does R205(c) say?",
        "Can a student work off campus?",
    ],
)
def test_questions_about_the_rules_are_not_verdict_shaped(question):
    assert not is_verdict_shaped(question)


def test_cost_uses_per_million_token_prices():
    assert cost_usd(Usage("claude-sonnet-5-5", 1_000_000, 100_000), PRICES) == 3.0
    assert cost_usd(Usage("claude-haiku-5-5", 2_000_000, 1_000_000), PRICES) == pytest.approx(0.7)


def test_an_unpriced_model_costs_nothing():
    assert cost_usd(Usage("unknown-model", 1_000_000, 1_000_000), PRICES) == 0.0
