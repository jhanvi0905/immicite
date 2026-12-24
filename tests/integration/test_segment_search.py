from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.cli import main
from app.domain.corpus import (
    Authority,
    ParsedDocument,
    ParsedSegment,
    Source,
    SourceKind,
    embedding_text,
)
from app.integrations.db.repository import PostgresCorpusRepository, PostgresSegmentSearch
from app.integrations.fakes import (
    FakeEmbedder,
    FakeSourceReader,
    InMemoryCorpusRepository,
    InMemorySegmentSearch,
)
from app.services.ingest import ingest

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
URL = "https://example.test/regs/section-1.html"
SECTION = ParsedSegment("R1", None, "section", 0, ("Part 1",), "", URL, date(2020, 1, 1))
FIRST = ParsedSegment(
    "R1(1)", "R1", "subsection", 1, ("Part 1",), "Permits expire.", URL, date(2020, 1, 1)
)
SECOND = ParsedSegment(
    "R1(2)", "R1", "subsection", 1, ("Part 1",), "Students may work.", URL, date(2021, 6, 1)
)
DOCUMENT = ParsedDocument((SECTION, FIRST, SECOND), date(2020, 1, 1))
AMENDED = replace(
    DOCUMENT, segments=(SECTION, FIRST, replace(SECOND, body="Students may not work."))
)


@pytest.fixture(params=["postgres", "memory"])
def store(request):
    """A corpus repository and the segment search that reads it."""
    if request.param == "memory":
        repository = InMemoryCorpusRepository()
        return repository, InMemorySegmentSearch(repository)
    engine = request.getfixturevalue("engine")
    return PostgresCorpusRepository(engine), PostgresSegmentSearch(engine)


async def test_get_current_returns_the_current_version_only(store):
    repository, search = store
    reader = FakeSourceReader({"regs": DOCUMENT})
    await ingest([SOURCE], reader, repository)
    reader.documents["regs"] = AMENDED
    await ingest([SOURCE], reader, repository)

    view = await search.get_current("R1(2)")

    assert view is not None
    assert view.body == "Students may not work."
    assert (view.ref, view.source_slug, view.source_title) == ("R1(2)", "regs", "Regulations")
    assert (view.authority, view.url, view.heading_path) == (
        Authority.REGULATIONS,
        URL,
        ("Part 1",),
    )
    assert view.context == "Regulations\nPart 1\nR1(2)"
    assert view.last_amended_on == date(2021, 6, 1)
    assert view.captured_on == datetime.now(UTC).date()


async def test_get_current_unknown_ref_is_none(store):
    repository, search = store
    await ingest([SOURCE], FakeSourceReader({"regs": DOCUMENT}), repository)

    assert await search.get_current("R999") is None


async def test_get_many_keeps_the_requested_order(store):
    repository, search = store
    await ingest([SOURCE], FakeSourceReader({"regs": DOCUMENT}), repository)
    first, second = await search.get_current("R1(1)"), await search.get_current("R1(2)")

    views = await search.get_many([second.id, uuid4(), first.id])

    assert [view.ref for view in views] == ["R1(2)", "R1(1)"]


async def test_text_search_ors_the_terms_of_a_long_question(store):
    repository, search = store
    await ingest([SOURCE], FakeSourceReader({"regs": DOCUMENT}), repository)
    expire = await search.get_current("R1(1)")

    found = await search.text_search("when do zorblat quixit flumph grelk permits vantoo", 10)

    assert found == [expire.id]


async def test_text_search_of_stopwords_only_is_empty(store):
    repository, search = store
    await ingest([SOURCE], FakeSourceReader({"regs": DOCUMENT}), repository)

    assert await search.text_search("is it?", 10) == []


async def test_search_ignores_segments_that_are_not_current(store):
    repository, search = store
    reader = FakeSourceReader({"regs": DOCUMENT})
    await ingest([SOURCE], reader, repository, FakeEmbedder())
    old = await search.get_current("R1(2)")
    reader.documents["regs"] = AMENDED
    await ingest([SOURCE], reader, repository, FakeEmbedder())
    new = await search.get_current("R1(2)")
    old_vector = FakeEmbedder.vector(embedding_text(old.context, old.body))

    by_vector = await search.vector_search(old_vector, 10)
    by_text = await search.text_search("students", 10)

    assert old.id not in by_vector and new.id in by_vector
    assert by_text == [new.id]


def test_show_an_unknown_ref_exits_1(database_url, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", database_url)

    assert main(["show", "R999"]) == 1
    assert capsys.readouterr().err.strip() == "no current segment R999"


ACT = SOURCE.model_copy(
    update={"slug": "act", "title": "Act", "authority": Authority.ACT, "ref_prefix": "A"}
)
ACT_SECTION = ParsedSegment("A1", None, "section", 0, (), "Words.", URL, None)


async def test_list_current_orders_by_authority_then_source_order_and_filters(store):
    repository, search = store
    reader = FakeSourceReader({"regs": DOCUMENT, "act": ParsedDocument((ACT_SECTION,), None)})
    await ingest([SOURCE, ACT], reader, repository)
    reader.documents["regs"] = AMENDED
    await ingest([SOURCE], reader, repository)

    everything = await search.list_current()
    regs_only = await search.list_current(["regs"])

    assert [view.ref for view in everything] == ["A1", "R1", "R1(1)", "R1(2)"]
    assert everything[-1].body == "Students may not work."
    assert [view.ref for view in regs_only] == ["R1", "R1(1)", "R1(2)"]
