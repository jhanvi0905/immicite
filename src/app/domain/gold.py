"""The gold set: hand-written questions and the refs that should be retrieved to answer them."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.domain.refs import ref_matches


class Expect(StrEnum):
    """What a good answer to the question does."""

    ANSWER = "answer"
    REFUSE = "refuse"  # the corpus cannot support an answer
    RULES_NOT_VERDICT = "rules_not_verdict"  # asks for a verdict; give the rules instead


class Category(StrEnum):
    """The kinds of question the gold set mixes (evals/cases/README.md)."""

    SIMPLE_FACT = "simple_fact"
    ANCHORED_IN_LAW = "anchored_in_law"
    SPANS_AUTHORITY_LEVELS = "spans_authority_levels"
    REFUSAL = "refusal"
    VERDICT_SHAPED = "verdict_shaped"


# A refusal case expects a refusal and a verdict-shaped case expects the rules; every other
# category expects an answer.
EXPECT_FOR_CATEGORY = {
    Category.REFUSAL: Expect.REFUSE,
    Category.VERDICT_SHAPED: Expect.RULES_NOT_VERDICT,
}


# How many cases of each category the PGWP gold set holds, published and held out
# together (ADR 0001; evals/cases/README.md).
TARGET_MIX = {
    Category.SIMPLE_FACT: 7,
    Category.ANCHORED_IN_LAW: 4,
    Category.SPANS_AUTHORITY_LEVELS: 3,
    Category.REFUSAL: 3,
    Category.VERDICT_SHAPED: 3,
}


class GoldCase(BaseModel):
    """One gold case: a question, the answer it expects, and the refs that support it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    question: str
    expect: Expect
    category: Category
    refs: tuple[str, ...] = ()

    @field_validator("refs")
    @classmethod
    def _refs_are_trimmed(cls, refs: tuple[str, ...]) -> tuple[str, ...]:
        for ref in refs:
            if not ref or ref != ref.strip():
                raise ValueError(f"ref must be non-empty, with no surrounding spaces: {ref!r}")
        return refs

    @model_validator(mode="after")
    def _refs_unless_refusal(self) -> "GoldCase":
        if self.expect is not Expect.REFUSE and not self.refs:
            raise ValueError(f"case {self.id} expects {self.expect.value}: needs at least one ref")
        return self

    @model_validator(mode="after")
    def _category_matches_expect(self) -> "GoldCase":
        required = EXPECT_FOR_CATEGORY.get(self.category, Expect.ANSWER)
        if self.expect is not required:
            raise ValueError(
                f"case {self.id}: category {self.category.value} goes with expect "
                f"{required.value}, not {self.expect.value}"
            )
        return self


def retrieval_hit(case: GoldCase, retrieved_refs: list[str], k: int = 5) -> bool:
    """True when every expected ref is matched by one of the first k retrieved refs.

    A refusal case with no refs is trivially a hit; retrieval is not scored on it.
    """
    top = retrieved_refs[:k]
    return all(any(ref_matches(expected, ref) for ref in top) for expected in case.refs)
