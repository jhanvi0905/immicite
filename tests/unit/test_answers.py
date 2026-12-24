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
    sonnet = Usage("claude-sonnet-5-5", 1_000_000, 100_000, requested_model="claude-sonnet-5-5")
    haiku = Usage("claude-haiku-5-5", 2_000_000, 1_000_000, requested_model="claude-haiku-5-5")
    assert cost_usd(sonnet, PRICES) == 3.0
    assert cost_usd(haiku, PRICES) == pytest.approx(0.7)


def test_an_unpriced_served_model_is_priced_at_the_requested_model():
    usage = Usage("unknown-model", 1_000_000, 100_000, requested_model="claude-sonnet-5-5")
    assert cost_usd(usage, PRICES) == 3.0


def test_a_model_unpriced_both_served_and_requested_costs_nothing():
    usage = Usage("unknown-model", 1_000_000, 1_000_000, requested_model="other-unknown")
    assert cost_usd(usage, PRICES) == 0.0
