"""The gold set: hand-written questions and the refs that should be retrieved to answer them."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, model_validator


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


class GoldCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    question: str
    expect: Expect
    category: Category
    refs: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _refs_unless_refusal(self) -> "GoldCase":
        if self.expect is not Expect.REFUSE and not self.refs:
            raise ValueError(f"case {self.id} expects {self.expect.value}: needs at least one ref")
        return self


# What may follow a ref in the ref of one of its parts (domain/refs.py): a nested label,
# a defined term, or a page subheading.
CHILD_SEPARATORS = ("(", "#", "/")


def ref_matches(expected: str, retrieved: str) -> bool:
    """True when the retrieved ref is the expected one or one of its descendant clauses.

    R205(c)(ii) matches R205(c); R205 does not, since it is broader than what was expected.
    """
    if retrieved == expected:
        return True
    rest = retrieved.removeprefix(expected)
    return rest != retrieved and rest.startswith(CHILD_SEPARATORS)


def retrieval_hit(case: GoldCase, retrieved_refs: list[str], k: int = 5) -> bool:
    """True when every expected ref is matched by one of the first k retrieved refs.

    A refusal case with no refs is trivially a hit; retrieval is not scored on it.
    """
    top = retrieved_refs[:k]
    return all(any(ref_matches(expected, ref) for ref in top) for expected in case.refs)
