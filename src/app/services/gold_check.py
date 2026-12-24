"""Checks gold cases against the corpus: every expected ref must name a current segment."""

from collections.abc import Iterable
from dataclasses import dataclass

from app.domain.corpus import SegmentView
from app.domain.gold import GoldCase
from app.domain.ports import SegmentSearch


@dataclass(frozen=True)
class CaseCheck:
    """A gold case with the segments its refs name and the refs that name none."""

    case: GoldCase
    segments: tuple[SegmentView, ...]
    missing: tuple[str, ...]


async def check_gold_cases(cases: Iterable[GoldCase], search: SegmentSearch) -> list[CaseCheck]:
    checks = []
    for case in cases:
        found = {ref: await search.get_current(ref) for ref in case.refs}
        checks.append(
            CaseCheck(
                case=case,
                segments=tuple(view for view in found.values() if view is not None),
                missing=tuple(ref for ref, view in found.items() if view is None),
            )
        )
    return checks
