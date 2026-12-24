"""The gold set: hand-written questions and the refs that should be retrieved to answer them."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.domain.answers import AnswerKind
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


# How deep in the retrieved refs an expected ref may sit and still count as found.
HIT_K = 5


def retrieval_hit(case: GoldCase, retrieved_refs: list[str], k: int = HIT_K) -> bool:
    """True when every expected ref is matched by one of the first k retrieved refs.

    A refusal case with no refs is trivially a hit; retrieval is not scored on it.
    """
    top = retrieved_refs[:k]
    return all(any(ref_matches(expected, ref) for ref in top) for expected in case.refs)


def percentile(values: Sequence[float], p: float) -> float:
    """The nearest-rank percentile: the smallest value with at least p of the values at or
    below it. 0.0 for no values."""
    if not values:
        return 0.0
    rank = max(math.ceil(p * len(values)), 1)
    return sorted(values)[rank - 1]


@dataclass(frozen=True)
class CaseResult:
    """How one gold case scored: the refs retrieved for its question, and whether they hit.

    The full eval also records the answer: its kind, how many of its citations the judge
    found supported, its uncited parts, whether it behaved as the case expects, and its cost
    and latency. A retrieval-only result leaves these at their defaults (`kind` None).
    """

    case: GoldCase
    retrieved_refs: tuple[str, ...]
    hit: bool
    kind: AnswerKind | None = None
    citations: int = 0
    supported: int = 0
    uncited_parts: int = 0
    behaviour_ok: bool | None = None
    cost_usd: float = 0.0
    latency_ms: int = 0


@dataclass(frozen=True)
class EvalRun:
    """One eval run: every case's result, when it ran, the settings it ran with, and the
    date of the corpus it ran against (None when unknown)."""

    results: tuple[CaseResult, ...]
    started_at: datetime
    settings: Mapping[str, str]
    corpus_as_of: date | None

    @property
    def scored(self) -> tuple[CaseResult, ...]:
        """The results retrieval is scored on: cases with expected refs."""
        return tuple(result for result in self.results if result.case.refs)

    @property
    def hits(self) -> int:
        """How many scored cases had every expected ref retrieved."""
        return sum(result.hit for result in self.scored)

    @property
    def hit_rate(self) -> float:
        """The share of scored cases whose every expected ref was retrieved; 0.0 if none."""
        return self.hits / len(self.scored) if self.scored else 0.0

    @property
    def answered(self) -> tuple[CaseResult, ...]:
        """The results of the full eval: cases that were asked, not only retrieved for."""
        return tuple(result for result in self.results if result.kind is not None)

    @property
    def citations(self) -> int:
        """How many citations the judge graded, across every answer."""
        return sum(result.citations for result in self.results)

    @property
    def supported(self) -> int:
        """How many graded citations the judge found supported their claim."""
        return sum(result.supported for result in self.results)

    @property
    def citation_support(self) -> float:
        """Supported citations over all citations graded; 0.0 if none."""
        return self.supported / self.citations if self.citations else 0.0

    @property
    def refusal_rules_cases(self) -> tuple[CaseResult, ...]:
        """The answered cases the behaviour target covers: refuse and rules-not-verdict."""
        targeted = (Expect.REFUSE, Expect.RULES_NOT_VERDICT)
        return tuple(result for result in self.answered if result.case.expect in targeted)

    @property
    def behaved(self) -> int:
        """How many refuse and rules-not-verdict cases behaved as expected."""
        return sum(bool(result.behaviour_ok) for result in self.refusal_rules_cases)

    @property
    def refusal_rules_rate(self) -> float:
        """The share of refuse and rules-not-verdict cases that were refused, or answered
        with no verdict, as expected; 0.0 if there were none."""
        cases = self.refusal_rules_cases
        return self.behaved / len(cases) if cases else 0.0

    @property
    def answer_cases(self) -> tuple[CaseResult, ...]:
        """The answered cases that expect an answer."""
        return tuple(result for result in self.answered if result.case.expect is Expect.ANSWER)

    @property
    def answer_cases_answered(self) -> int:
        """How many answer cases were answered rather than refused."""
        return sum(bool(result.behaviour_ok) for result in self.answer_cases)

    @property
    def uncited_parts_total(self) -> int:
        """Uncited parts long enough to be claims, across every answer."""
        return sum(result.uncited_parts for result in self.results)

    @property
    def latency_p50_ms(self) -> float:
        """The median answer latency; 0.0 if nothing was answered."""
        return percentile([result.latency_ms for result in self.answered], 0.5)

    @property
    def latency_p95_ms(self) -> float:
        """The 95th percentile answer latency; 0.0 if nothing was answered."""
        return percentile([result.latency_ms for result in self.answered], 0.95)

    @property
    def cost_per_answer_usd(self) -> float:
        """The mean cost of an answer, refusals included; 0.0 if none."""
        answered = self.answered
        return sum(r.cost_usd for r in answered) / len(answered) if answered else 0.0
