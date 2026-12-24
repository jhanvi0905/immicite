from datetime import date

import pytest

from app.domain.answers import AnswerKind, ModelPart, Usage
from app.domain.corpus import Authority, ParsedDocument, ParsedSegment, Source, SourceKind
from app.integrations.fakes import (
    FakeAnswerModel,
    FakeEmbedder,
    FakeSourceReader,
    InMemoryCorpusRepository,
    InMemorySegmentSearch,
    InMemoryTraceStore,
)
from app.services.answering import ask
from app.services.ingest import ingest

PRICES = {"fake-model": (2.0, 10.0)}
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
        segment("R205(c)", "is designated by the Minister for students"),
        segment("R186", "A foreign national may work without a work permit"),
    ),
    date(2020, 1, 1),
)


@pytest.fixture
async def search():
    repository = InMemoryCorpusRepository()
    await ingest([SOURCE], FakeSourceReader({"regs": DOCUMENT}), repository, FakeEmbedder())
    return InMemorySegmentSearch(repository)


async def run(search, model, question="Can a student work without a work permit?"):
    return await ask(question, search=search, embedder=FakeEmbedder(), model=model, prices=PRICES)


async def test_cites_are_numbered_by_first_use_and_mapped_to_segments(search):
    model = FakeAnswerModel(
        parts=(
            ModelPart("First claim.", ((2, "c"),)),
            ModelPart("Second claim.", ((0, "a"),)),
            ModelPart("Third claim.", ((2, "c2"),)),
        )
    )

    result = await run(search, model)

    assert result.kind is AnswerKind.ANSWER
    sent = [s.ref for s in model.received]
    assert [c.number for c in result.citations] == [1, 2]
    assert [c.segment.ref for c in result.citations] == [sent[2], sent[0]]
    assert result.citations[0].cited_texts == ("c", "c2")
    assert [p.citation_numbers for p in result.parts] == [(1,), (2,), (1,)]


async def test_an_answer_with_no_citations_becomes_a_refusal(search):
    result = await run(search, FakeAnswerModel(parts=(ModelPart("Not covered.", ()),)))

    assert result.kind is AnswerKind.REFUSAL
    assert result.retrieval.refs
    assert result.citations == ()


async def test_uncited_parts_are_counted(search):
    parts = (
        ModelPart("A cited claim.", ((0, "x"),)),
        ModelPart("An uncited claim that is long enough to count.", ()),
        ModelPart("  Short, uncited.  ", ()),
    )

    result = await run(search, FakeAnswerModel(parts=parts))

    assert result.kind is AnswerKind.ANSWER
    assert result.uncited_parts == 1


async def test_a_part_whose_cites_all_name_segments_not_sent_counts_as_uncited(search):
    parts = (
        ModelPart("A cited claim.", ((0, "x"),)),
        ModelPart("A claim citing only a segment that was never sent.", ((99, "y"),)),
    )

    result = await run(search, FakeAnswerModel(parts=parts))

    assert result.parts[1].citation_numbers == ()
    assert result.uncited_parts == 1


async def test_a_model_failure_is_an_error_result_not_an_exception(search):
    result = await run(search, FakeAnswerModel(raises=RuntimeError("boom")))

    assert result.kind is AnswerKind.ERROR
    assert "boom" in result.error
    assert result.retrieval.refs
    assert result.usage is None


async def test_a_model_refusal_stop_reason_is_a_refusal(search):
    parts = (ModelPart("Partial text.", ((0, "x"),)),)

    result = await run(search, FakeAnswerModel(parts=parts, stop_reason="refusal"))

    assert result.kind is AnswerKind.REFUSAL
    assert result.citations == ()
    assert result.error is None


async def test_a_verdict_shaped_question_gets_the_notice(search):
    model = FakeAnswerModel(parts=(ModelPart("A claim.", ((0, "x"),)),))

    verdict = await run(search, model, "I did a 7-month program, do I qualify for a work permit?")
    rules = await run(search, model, "What is the minimum program length for a work permit?")

    assert verdict.verdict_notice
    assert not rules.verdict_notice


async def test_an_answer_carries_its_cost(search):
    model = FakeAnswerModel(
        parts=(ModelPart("A claim.", ((0, "x"),)),),
        usage=Usage("fake-model", 1_000_000, 100_000, requested_model="fake-model"),
    )

    result = await run(search, model)

    assert result.cost_usd == 3.0
    assert result.usage.input_tokens == 1_000_000


async def test_an_unpriced_served_model_is_priced_at_the_requested_model_with_a_warning(
    search, caplog
):
    usage = Usage("fake-fallback", 1_000_000, 100_000, requested_model="fake-model")
    model = FakeAnswerModel(parts=(ModelPart("A claim.", ((0, "x"),)),), usage=usage)

    result = await run(search, model)

    assert result.cost_usd == 3.0
    assert "fake-fallback" in caplog.text


async def test_an_answer_cut_off_at_max_tokens_is_an_error(search):
    parts = (ModelPart("A claim that stops mid", ((0, "x"),)),)

    result = await run(search, FakeAnswerModel(parts=parts, stop_reason="max_tokens"))

    assert result.kind is AnswerKind.ERROR
    assert "max_tokens" in result.error


async def test_every_ask_is_recorded_including_errors(search):
    traces = InMemoryTraceStore()
    answering = FakeAnswerModel(parts=(ModelPart("A claim.", ((0, "x"),)),))
    failing = FakeAnswerModel(raises=RuntimeError("boom"))

    answered = await ask(
        "q1", search=search, embedder=FakeEmbedder(), model=answering, prices=PRICES, traces=traces
    )
    failed = await ask(
        "q2", search=search, embedder=FakeEmbedder(), model=failing, prices=PRICES, traces=traces
    )

    assert traces.results == [answered, failed]
    assert [r.kind for r in traces.results] == [AnswerKind.ANSWER, AnswerKind.ERROR]


class RaisingEmbedder(FakeEmbedder):
    async def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("embedder down")


async def test_a_retrieval_failure_is_a_recorded_error(search):
    traces = InMemoryTraceStore()

    result = await ask(
        "Can a student work?",
        search=search,
        embedder=RaisingEmbedder(),
        model=FakeAnswerModel(),
        prices=PRICES,
        traces=traces,
    )

    assert result.kind is AnswerKind.ERROR
    assert result.error == "embedder down"
    assert result.retrieval.segments == ()
    assert result.usage is None
    assert traces.results == [result]


class RaisingTraceStore:
    async def record(self, result):
        raise RuntimeError("database down")


async def test_a_trace_failure_is_logged_and_the_answer_still_returned(search, caplog):
    model = FakeAnswerModel(parts=(ModelPart("A claim.", ((0, "x"),)),))

    result = await ask(
        "q",
        search=search,
        embedder=FakeEmbedder(),
        model=model,
        prices=PRICES,
        traces=RaisingTraceStore(),
    )

    assert result.kind is AnswerKind.ANSWER
    assert "database down" in caplog.text
