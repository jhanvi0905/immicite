from uuid import uuid4

from app.domain.retrieval import find_refs, reciprocal_rank_fusion


def test_find_refs_reads_house_and_spoken_forms():
    assert find_refs("Does R205(c)(ii) or IRPA s. 40(1) apply?") == ["R205(c)(ii)", "A40(1)"]
    assert find_refs("What does IRPR 205(c) say?") == ["R205(c)"]
    assert find_refs("section 186 of the IRPR") == ["R186"]
    assert find_refs("Is R2(1)(b)(i.1) met?") == ["R2(1)(b)(i.1)"]
    assert find_refs("How long is a PGWP?") == []


def test_find_refs_lowercases_labels_to_the_house_form():
    assert find_refs("IRPR 205(C)") == ["R205(c)"]
    assert find_refs("section 186(W) of the IRPR") == ["R186(w)"]
    assert find_refs("R205(C)") == ["R205(c)"]
    assert find_refs("A40(1)(B)(II)") == ["A40(1)(b)(ii)"]


def test_find_refs_returns_a_repeated_ref_once():
    assert find_refs("R205(c) and R205(c)") == ["R205(c)"]


def test_rrf_rewards_agreement_between_rankings():
    a, b, c = uuid4(), uuid4(), uuid4()
    assert reciprocal_rank_fusion([[a, b, c], [b, c, a]]) == [b, a, c]


def test_rrf_keeps_items_found_by_one_ranking_only():
    a, b = uuid4(), uuid4()
    assert reciprocal_rank_fusion([[a], []]) == [a]
    assert reciprocal_rank_fusion([[], [b]]) == [b]
