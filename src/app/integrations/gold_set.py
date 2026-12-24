"""Loads the gold set from `{cases: [...]}` YAML files (format: evals/cases/README.md)."""

from collections.abc import Iterable
from pathlib import Path

import yaml

from app.domain.gold import GoldCase


def load_gold_set(paths: Iterable[Path]) -> list[GoldCase]:
    cases = [GoldCase.model_validate(entry) for path in paths for entry in _entries(path)]
    ids = [case.id for case in cases]
    duplicates = sorted({case_id for case_id in ids if ids.count(case_id) > 1})
    if duplicates:
        raise ValueError(f"duplicate case ids: {', '.join(duplicates)}")
    return cases


def _entries(path: Path) -> list:
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict) or not isinstance(data.get("cases"), list):
        raise ValueError(f"{path}: expected a top-level `cases` list")  # noqa: TRY004 (bad file content)
    return data["cases"]
