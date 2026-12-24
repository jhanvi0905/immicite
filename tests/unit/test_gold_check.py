from app.domain.corpus import Authority, ParsedDocument, ParsedSegment, Source, SourceKind
from app.domain.gold import GoldCase
from app.integrations.fakes import FakeSourceReader, InMemoryCorpusRepository, InMemorySegmentSearch
from app.services.gold_check import check_gold_cases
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
DOCUMENT = ParsedDocument(
    (
        ParsedSegment("R1", None, "section", 0, (), "", URL, None),
        ParsedSegment("R1(1)", "R1", "subsection", 1, (), "Permits expire.", URL, None),
    ),
    None,
)


async def search_with_corpus() -> InMemorySegmentSearch:
    repository = InMemoryCorpusRepository()
    await ingest([SOURCE], FakeSourceReader({"regs": DOCUMENT}), repository)
    return InMemorySegmentSearch(repository)


async def test_each_case_gets_the_segments_its_refs_name_and_the_refs_that_resolve_to_none():
    search = await search_with_corpus()
    case = GoldCase(
        id="expiry",
        question="When do permits expire?",
        expect="answer",
        category="simple_fact",
        refs=("R1(1)", "R1(9)", "R1"),
    )

    [check] = await check_gold_cases([case], search)

    assert check.case == case
    assert [segment.ref for segment in check.segments] == ["R1(1)", "R1"]
    assert check.missing == ("R1(9)",)


async def test_a_refusal_case_with_no_refs_has_nothing_missing():
    search = await search_with_corpus()
    case = GoldCase(id="health", question="Who covers me?", expect="refuse", category="refusal")

    [check] = await check_gold_cases([case], search)

    assert check.segments == () and check.missing == ()
