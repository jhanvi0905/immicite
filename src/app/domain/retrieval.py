"""Retrieval rules: reading refs out of a question, fusing ranked lists, and the result."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from app.domain.corpus import SegmentView

# A section number and its nested labels: 205(c)(ii), 2(1)(b)(i.1), 117.1(2). Labels are
# read in either case and lowercased to the house form.
_NUMBER = r"\d+(?:\.\d+)?"
_LABELS = r"(?:\((?:\d+|[a-zA-Z]+)(?:\.\d+)?\))*"
_PROVISION = rf"({_NUMBER}{_LABELS})"
_PREFIXES = {"IRPA": "A", "IRPR": "R"}
_KIND = r"(?:s\.|ss\.|section|subsection|para\.|paragraph)"

# House form: R205(c), A40(1).
_HOUSE = re.compile(rf"\b([RA]){_PROVISION}(?![\w(])")
# "IRPR 205(c)", "IRPA s. 40(1)".
_LAW_FIRST = re.compile(rf"\b(IRPA|IRPR)\s+(?:{_KIND}\s*)?{_PROVISION}", re.IGNORECASE)
# "section 186 of the IRPR".
_LAW_LAST = re.compile(rf"\b{_KIND}\s*{_PROVISION}\s+of\s+(?:the\s+)?(IRPA|IRPR)\b", re.IGNORECASE)


def find_refs(question: str) -> list[str]:
    """Refs named in the question, in the house form, in order of appearance, once each."""
    found: list[tuple[int, str]] = []
    for match in _HOUSE.finditer(question):
        found.append((match.start(), match[1] + match[2].lower()))
    for match in _LAW_FIRST.finditer(question):
        found.append((match.start(), _PREFIXES[match[1].upper()] + match[2].lower()))
    for match in _LAW_LAST.finditer(question):
        found.append((match.start(), _PREFIXES[match[2].upper()] + match[1].lower()))
    return list(dict.fromkeys(ref for _, ref in sorted(found)))


# The rank offset in reciprocal rank fusion: larger values flatten the gap between ranks.
RRF_K = 60


def reciprocal_rank_fusion(rankings: Sequence[Sequence[UUID]], k: int = RRF_K) -> list[UUID]:
    """Fuse ranked lists: each item scores 1 / (k + rank) in every list it appears in.

    Ties keep the order in which the items were first seen.
    """
    scores: dict[UUID, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)
    return sorted(scores, key=lambda item: -scores[item])


@dataclass(frozen=True)
class RetrievedSegment:
    """A retrieved segment and how it was found. Ranks are 1-based; None if not in that list."""

    segment: SegmentView
    routed: bool
    vector_rank: int | None
    text_rank: int | None


@dataclass(frozen=True)
class Retrieval:
    question: str
    segments: tuple[RetrievedSegment, ...]

    @property
    def refs(self) -> list[str]:
        return [s.segment.ref for s in self.segments]
