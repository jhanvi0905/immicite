from datetime import date

import pytest

from app.domain.corpus import Authority, ParsedDocument, ParsedSegment, Source, SourceKind
from app.integrations.fakes import (
    FakeEmbedder,
    FakeSourceReader,
    InMemoryCorpusRepository,
    InMemorySegmentSearch,
)
from app.services.ingest import ingest
from app.services.retrieval import retrieve

SOURCE = Source(
    slug="regs",
    title="Regulations",
    authority=Authority.REGULATIONS,
    kind=SourceKind.LAW_XML,
    url="https://example.test/regs.xml",
    licence="test",
    ref_prefix="R",
    web_url="https://example.test/regs/",
)
URL = "https://example.test/regs/section-205.html"


def segment(ref: str, parent: str | None, body: str) -> ParsedSegment:
    return ParsedSegment(ref, parent, "paragraph", 1, ("Part 11",), body, URL, date(2020, 1, 1))


DOCUMENT = ParsedDocument(
    (
        segment("R205", None, "A work permit may be issued if the work"),
        segment("R205(a)", "R205", "would create significant benefits for Canadians"),
        segment("R205(b)", "R205", "would create reciprocal employment for Canadians"),
        segment("R205(c)", "R205", "is designated by the Minister for students"),
        segment("R186", None, "A foreign national may work without a work permit"),
    ),
    date(2020, 1, 1),
)


@pytest.fixture
async def search_with_corpus():
    repository = InMemoryCorpusRepository()
    await ingest([SOURCE], FakeSourceReader({"regs": DOCUMENT}), repository, FakeEmbedder())
    return InMemorySegmentSearch(repository)


async def test_an_exact_ref_is_routed_first(search_with_corpus):
    r = await retrieve("What does R205(c) say?", search_with_corpus, FakeEmbedder())

    assert r.segments[0].segment.ref == "R205(c)"
    assert r.segments[0].routed
    assert r.refs[0] == "R205(c)"


async def test_an_unknown_ref_falls_back_to_search(search_with_corpus):
    r = await retrieve("What does R999(z) say?", search_with_corpus, FakeEmbedder())

    assert r.segments
    assert not any(s.routed for s in r.segments)


async def test_a_stopword_question_still_returns_vector_results(search_with_corpus):
    r = await retrieve("is it?", search_with_corpus, FakeEmbedder())

    assert r.segments
    assert all(s.text_rank is None and s.vector_rank is not None for s in r.segments)


async def test_retrieval_keeps_at_most_k(search_with_corpus):
    r = await retrieve("work permit", search_with_corpus, FakeEmbedder(), keep=3)

    assert len(r.segments) == 3


async def test_a_routed_segment_is_not_repeated_by_search(search_with_corpus):
    r = await retrieve("R205(c) designated students", search_with_corpus, FakeEmbedder())

    assert r.refs.count("R205(c)") == 1
    assert r.segments[0].text_rank == 1
