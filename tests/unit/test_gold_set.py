from pathlib import Path

import pytest

from app.domain.gold import Expect
from app.integrations.gold_set import load_gold_set

CASE = """
  - id: {id}
    question: Can I apply?
    expect: refuse
    category: refusal
"""


def write(tmp_path: Path, name: str, *ids: str) -> Path:
    path = tmp_path / name
    path.write_text("cases:" + "".join(CASE.format(id=case_id) for case_id in ids))
    return path


def test_loads_cases_from_every_file_in_order(tmp_path):
    cases = load_gold_set([write(tmp_path, "a.yaml", "a1", "a2"), write(tmp_path, "b.yaml", "b1")])

    assert [c.id for c in cases] == ["a1", "a2", "b1"]
    assert cases[0].expect is Expect.REFUSE


def test_duplicate_ids_across_files_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="duplicate case ids: a1"):
        load_gold_set([write(tmp_path, "a.yaml", "a1"), write(tmp_path, "b.yaml", "a1")])
