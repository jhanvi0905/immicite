"""Deterministic in-memory stand-ins for the ports. Used by tests; they touch no network."""

import hashlib
import math
import re
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from app.domain.answers import AskResult, ModelAnswer, ModelPart, Usage
from app.domain.corpus import (
    ParsedDocument,
    SegmentView,
    Source,
    SourceStatus,
    StoredSegmentText,
    embedding_text,
)
from app.domain.hashing import text_hash
from app.domain.ports import IngestAlreadyRunning

EMBEDDING_DIMENSIONS = 1024
# A few English stopwords, so the fake's text search ignores them as Postgres does.
STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "does",
        "for",
        "from",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "may",
        "of",
        "on",
        "or",
        "say",
        "says",
        "the",
        "this",
        "to",
        "was",
        "what",
        "when",
        "which",
        "who",
        "will",
        "with",
    }
)


class FakeSourceReader:
    """Serves documents set by the test, keyed by source slug."""

    def __init__(self, documents: dict[str, ParsedDocument] | None = None) -> None:
        self.documents = documents or {}

    async def read(self, source: Source) -> tuple[bytes, ParsedDocument]:
        if source.slug not in self.documents:
            raise LookupError(f"no document for {source.slug}")
        return source.slug.encode(), self.documents[source.slug]


class FakeEmbedder:
    """Maps each text to a fixed vector derived from its hash, and records what it was asked.

    A text longer than `limit` characters counts as over the model's input limit.
    """

    def __init__(self, limit: int | None = None) -> None:
        self.embedded: list[str] = []
        self.limit = limit

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.embedded.extend(texts)
        return [self.vector(text) for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self.vector(text)

    def truncated(self, texts: Sequence[str]) -> list[bool]:
        return [self.limit is not None and len(text) > self.limit for text in texts]

    @staticmethod
    def vector(text: str) -> list[float]:
        digest = hashlib.sha256(text.encode()).digest()
        return [digest[i % len(digest)] / 255 for i in range(EMBEDDING_DIMENSIONS)]


class FakeAnswerModel:
    """Returns the parts set by the test, or raises `raises`, and records the segments sent."""

    def __init__(
        self,
        parts: Sequence[ModelPart] = (),
        raises: Exception | None = None,
        stop_reason: str = "end_turn",
        usage: Usage | None = None,
    ) -> None:
        self.parts = tuple(parts)
        self.raises = raises
        self.stop_reason = stop_reason
        self.usage = usage or Usage("fake-model", 1000, 100, requested_model="fake-model")
        self.received: list[SegmentView] = []

    async def answer(self, question: str, segments: Sequence[SegmentView]) -> ModelAnswer:
        self.received = list(segments)
        if self.raises is not None:
            raise self.raises
        return ModelAnswer(self.parts, self.usage, self.stop_reason)


class FakeJudge:
    """Gives the same verdicts for every call, and records the calls it was asked."""

    def __init__(self, supported: bool = True, verdict: bool = False) -> None:
        self.supported = supported
        self.verdict = verdict
        self.citation_calls: list[tuple[str, str]] = []
        self.verdict_calls: list[tuple[str, str]] = []

    async def citation_supported(self, claim: str, cited_text: str) -> bool:
        self.citation_calls.append((claim, cited_text))
        return self.supported

    async def gives_verdict(self, question: str, answer_text: str) -> bool:
        self.verdict_calls.append((question, answer_text))
        return self.verdict


class InMemoryTraceStore:
    """Keeps every recorded result, in order."""

    def __init__(self) -> None:
        self.results: list[AskResult] = []

    async def record(self, result: AskResult) -> UUID:
        self.results.append(result)
        return uuid4()


@dataclass
class _Segment:
    id: UUID
    ref: str
    context: str
    body: str
    text_hash: str
    embedding: list[float] | None
    truncated: bool = False
    heading_path: tuple[str, ...] = ()
    url: str = ""
    last_amended_on: date | None = None


@dataclass
class _Version:
    id: UUID
    content_hash: str
    segments: list[_Segment]
    captured_on: date


@dataclass
class _SourceRow:
    id: UUID
    source: Source
    versions: list[_Version] = field(default_factory=list)
    last_checked_at: datetime | None = None
    retired: bool = False


class InMemoryCorpusRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, _SourceRow] = {}
        self._locked = False

    @asynccontextmanager
    async def ingest_lock(self) -> AsyncIterator[None]:
        if self._locked:
            raise IngestAlreadyRunning("another ingest is running")
        self._locked = True
        try:
            yield
        finally:
            self._locked = False

    async def upsert_source(self, source: Source) -> UUID:
        for row in self.rows.values():
            if row.source.slug == source.slug:
                row.source = source
                return row.id
        row = _SourceRow(uuid4(), source)
        self.rows[row.id] = row
        return row.id

    async def current_content_hash(self, source_id: UUID) -> str | None:
        row = self.rows[source_id]
        return row.versions[-1].content_hash if row.versions and not row.retired else None

    async def retire_missing(self, keep_slugs: Sequence[str]) -> list[str]:
        retired = []
        for row in self.rows.values():
            if row.source.slug not in keep_slugs and self.current(row.id):
                row.retired = True
                retired.append(row.source.slug)
        return sorted(retired)

    async def mark_checked(self, source_id: UUID, at: datetime) -> None:
        self.rows[source_id].last_checked_at = at

    async def embedded_text_hashes(self, source_id: UUID) -> dict[str, str]:
        return {s.ref: s.text_hash for s in self.current(source_id) if s.embedding is not None}

    async def add_version(
        self,
        source_id: UUID,
        source: Source,
        content_hash: str,
        raw: bytes,
        document: ParsedDocument,
        captured_at: datetime,
        embeddings: Mapping[str, list[float]],
        contexts: Mapping[str, str],
        truncated: Collection[str] = (),
    ) -> UUID:
        previous = {s.ref: s for s in self.current(source_id)}
        segments = []
        for parsed in document.segments:
            context = contexts[parsed.ref]
            hash_ = text_hash(context, parsed.body)
            embedding = embeddings.get(parsed.ref)
            was_truncated = parsed.ref in truncated
            old = previous.get(parsed.ref)
            if embedding is None and old is not None and old.text_hash == hash_:
                embedding, was_truncated = old.embedding, old.truncated
            segments.append(
                _Segment(
                    uuid4(),
                    parsed.ref,
                    context,
                    parsed.body,
                    hash_,
                    embedding,
                    was_truncated,
                    parsed.heading_path,
                    parsed.url,
                    parsed.last_amended_on,
                )
            )
        version = _Version(uuid4(), content_hash, segments, captured_at.astimezone(UTC).date())
        row = self.rows[source_id]
        row.versions.append(version)
        row.retired = False
        row.last_checked_at = captured_at
        return version.id

    async def unembedded_current(self, limit: int) -> list[StoredSegmentText]:
        missing = [
            StoredSegmentText(s.id, s.ref, s.context, s.body)
            for source_id in self.rows
            for s in self.current(source_id)
            if s.embedding is None and s.body
        ]
        return missing[:limit]

    async def set_embeddings(
        self, embeddings: Mapping[UUID, list[float]], truncated: Collection[UUID] = ()
    ) -> None:
        for source_id in self.rows:
            for segment in self.current(source_id):
                if segment.id in embeddings:
                    segment.embedding = embeddings[segment.id]
                    segment.truncated = segment.id in truncated

    async def embedded_current_longer_than(self, min_bytes: int) -> list[StoredSegmentText]:
        return [
            StoredSegmentText(s.id, s.ref, s.context, s.body)
            for source_id in self.rows
            for s in self.current(source_id)
            if s.embedding is not None
            and len(embedding_text(s.context, s.body).encode()) > min_bytes
        ]

    async def set_truncated(self, truncated: Mapping[UUID, bool]) -> None:
        for source_id in self.rows:
            for segment in self.current(source_id):
                if segment.id in truncated:
                    segment.truncated = truncated[segment.id]

    async def status(self) -> list[SourceStatus]:
        return [
            SourceStatus(
                slug=row.source.slug,
                authority=row.source.authority.value,
                versions=len(row.versions),
                current_segments=len(self.current(row.id)),
                unembedded_segments=sum(
                    1 for s in self.current(row.id) if s.embedding is None and s.body
                ),
                truncated_segments=sum(
                    1 for s in self.current(row.id) if s.embedding is not None and s.truncated
                ),
                published_on=None,
                last_checked_at=row.last_checked_at,
            )
            for row in self.rows.values()
        ]

    def current(self, source_id: UUID) -> list[_Segment]:
        """The segments of the source's latest version, unless the source is retired."""
        row = self.rows[source_id]
        return row.versions[-1].segments if row.versions and not row.retired else []


class InMemorySegmentSearch:
    """Reads segments back from an InMemoryCorpusRepository."""

    def __init__(self, repository: InMemoryCorpusRepository) -> None:
        self._repository = repository

    async def get_current(self, ref: str) -> SegmentView | None:
        for row in self._repository.rows.values():
            for segment in self._repository.current(row.id):
                if segment.ref == ref:
                    return self._view(row, row.versions[-1], segment)
        return None

    async def get_many(self, ids: Sequence[UUID]) -> list[SegmentView]:
        by_id = {
            segment.id: self._view(row, version, segment)
            for row in self._repository.rows.values()
            for version in row.versions
            for segment in version.segments
        }
        return [by_id[id_] for id_ in ids if id_ in by_id]

    async def list_current(self, source_slugs: Collection[str] = ()) -> list[SegmentView]:
        rows = sorted(
            (
                row
                for row in self._repository.rows.values()
                if not source_slugs or row.source.slug in source_slugs
            ),
            key=lambda row: (row.source.authority.rank, row.source.slug),
        )
        return [
            self._view(row, row.versions[-1], segment)
            for row in rows
            for segment in self._repository.current(row.id)
        ]

    async def vector_search(self, embedding: list[float], limit: int) -> list[UUID]:
        """Nearest by cosine similarity to the stored fake vectors."""
        scored = [
            (_cosine(embedding, segment.embedding), segment.id)
            for segment in self._current()
            if segment.embedding is not None
        ]
        return [id_ for _, id_ in sorted(scored, key=lambda pair: -pair[0])][:limit]

    async def text_search(self, query: str, limit: int) -> list[UUID]:
        """Ranked by how many of the query's terms appear in context plus body."""
        terms = _terms(query)
        scored = [
            (len(terms & _terms(segment.context + " " + segment.body)), segment.id)
            for segment in self._current()
        ]
        matched = [pair for pair in scored if pair[0]]
        return [id_ for _, id_ in sorted(matched, key=lambda pair: -pair[0])][:limit]

    def _current(self) -> list[_Segment]:
        return [s for row_id in self._repository.rows for s in self._repository.current(row_id)]

    @staticmethod
    def _view(row: _SourceRow, version: _Version, segment: _Segment) -> SegmentView:
        return SegmentView(
            id=segment.id,
            ref=segment.ref,
            source_slug=row.source.slug,
            source_title=row.source.title,
            authority=row.source.authority,
            url=segment.url,
            heading_path=segment.heading_path,
            context=segment.context,
            body=segment.body,
            last_amended_on=segment.last_amended_on,
            captured_on=version.captured_on,
        )


def _terms(text: str) -> set[str]:
    return {word for word in re.findall(r"\w+", text.lower()) if word not in STOPWORDS}


def _cosine(a: list[float], b: list[float]) -> float:
    norms = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / norms if norms else 0.0
