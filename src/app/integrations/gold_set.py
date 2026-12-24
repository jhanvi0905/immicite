"""Loads the gold set from `{cases: [...]}` YAML files (format: evals/cases/README.md)."""

from collections.abc import Iterable
from pathlib import Path

import yaml

from app.domain.gold import GoldCase


def load_gold_set(paths: Iterable[Path]) -> list[GoldCase]:
    cases = [
        GoldCase.model_validate(entry)
        for path in paths
        for entry in yaml.safe_load(path.read_text())["cases"]
    ]
    ids = [case.id for case in cases]
    duplicates = sorted({case_id for case_id in ids if ids.count(case_id) > 1})
    if duplicates:
        raise ValueError(f"duplicate case ids: {', '.join(duplicates)}")
    return cases
