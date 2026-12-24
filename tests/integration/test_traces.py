from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.domain.answers import AnswerKind, ModelPart, Usage
from app.domain.corpus import Authority, ParsedDocument, ParsedSegment, Source, SourceKind
from app.integrations.db.repository import PostgresSegmentSearch, PostgresTraceStore
from app.integrations.fakes import FakeAnswerModel, FakeEmbedder, FakeSourceReader
from app.services.answering import ask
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
URL = "https://example.test/regs/section-205.html"


def segment(ref: str, body: str) -> ParsedSegment:
    return ParsedSegment(ref, None, "section", 1, ("Part 11",), body, URL, date(2020, 1, 1))


DOCUMENT = ParsedDocument(
    (
        segment("R205", "A work permit may be issued if the work"),
        segment("R186", "A foreign national may work without a work permit"),
    ),
    date(2020, 1, 1),
)


async def test_a_trace_round_trips_refs_ranks_and_cost(engine, repository):
    await ingest([SOURCE], FakeSourceReader({"regs": DOCUMENT}), repository, FakeEmbedder())
    model = FakeAnswerModel(
        parts=(
            ModelPart("A permit may be issued.", ((0, "A work permit may be issued"),)),
            ModelPart("A claim with no citation, long enough to count.", ()),
        ),
        usage=Usage("fake-model", 1_000_000, 100_000, requested_model="fake-model"),
    )

    result = await ask(
        "What does R205 say about a work permit?",
        search=PostgresSegmentSearch(engine),
        embedder=FakeEmbedder(),
        model=model,
        prices={"fake-model": (2.0, 10.0)},
        traces=PostgresTraceStore(engine),
    )

    async with engine.connect() as conn:
        row = (await conn.execute(text("SELECT * FROM answers"))).mappings().one()
    assert row["question"] == "What does R205 say about a work permit?"
    assert row["kind"] == AnswerKind.ANSWER
    assert row["model"] == "fake-model"
    assert row["retrieved"][0] == {
        "ref": "R205",
        "routed": True,
        "vector_rank": result.retrieval.segments[0].vector_rank,
        "text_rank": result.retrieval.segments[0].text_rank,
    }
    assert [r["ref"] for r in row["retrieved"]] == result.retrieval.refs
    assert any(r["text_rank"] is not None for r in row["retrieved"])
    assert row["cited_refs"] == ["R205"]
    assert row["uncited_parts"] == 1
    assert (row["input_tokens"], row["output_tokens"]) == (1_000_000, 100_000)
    assert row["cost_usd"] == Decimal("3.000000")
    assert row["latency_ms"] == result.latency_ms
    assert row["error"] is None
    assert row["answer"]["parts"][0] == {"text": "A permit may be issued.", "citations": [1]}
    assert row["answer"]["citations"] == [
        {"number": 1, "ref": "R205", "cited_texts": ["A work permit may be issued"]}
    ]
