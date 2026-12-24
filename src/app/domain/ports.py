"""Ports the services depend on. Integrations implement them; tests use fakes."""

from collections.abc import Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.domain.answers import AskResult, ModelAnswer
from app.domain.corpus import ParsedDocument, SegmentView, Source, SourceStatus, StoredSegmentText


class IngestAlreadyRunning(Exception):
    """Another ingest holds the lock."""


class SourceReader(Protocol):
    async def read(self, source: Source) -> tuple[bytes, ParsedDocument]:
        """Fetch a source and parse it. Returns the raw payload and its segments."""
        ...


class Embedder(Protocol):
    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed segment texts for storage."""
        ...

    async def embed_query(self, text: str) -> list[float]:
        """Embed a question for searching the stored segments."""
        ...

    def truncated(self, texts: Sequence[str]) -> list[bool]:
        """For each text, whether it is over the model's input limit.

        `embed` still embeds such a text, but only its start: the rest has no vector.
        """
        ...


class CorpusRepository(Protocol):
    def ingest_lock(self) -> AbstractAsyncContextManager[None]:
        """Hold the single ingest lock, or raise IngestAlreadyRunning."""
        ...

    async def upsert_source(self, source: Source) -> UUID: ...

    async def current_content_hash(self, source_id: UUID) -> str | None:
        """Content hash of the version whose segments are current, if there is one."""
        ...

    async def retire_missing(self, keep_slugs: Sequence[str]) -> list[str]:
        """Make the segments of every source not in `keep_slugs` non-current.

        Returns the slugs retired. Their versions are kept.
        """
        ...

    async def mark_checked(self, source_id: UUID, at: datetime) -> None: ...

    async def embedded_text_hashes(self, source_id: UUID) -> dict[str, str]:
        """Ref -> text hash, for the source's current segments that have an embedding."""
        ...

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
        """Append a version and make its segments the current ones, atomically.

        Embeddings and contexts are keyed by ref; `truncated` names the refs whose embedding
        covers only the start of their text. Each segment stores its context, and its text
        hash covers context and body. A segment without an embedding keeps the previous
        version's, and whether it was truncated, when its text hash is unchanged.
        """
        ...

    async def unembedded_current(self, limit: int) -> list[StoredSegmentText]:
        """Current segments with text but no embedding."""
        ...

    async def set_embeddings(
        self, embeddings: Mapping[UUID, list[float]], truncated: Collection[UUID] = ()
    ) -> None:
        """Store embeddings by segment id; `truncated` names those covering only the start."""
        ...

    async def embedded_current_longer_than(self, min_bytes: int) -> list[StoredSegmentText]:
        """Current embedded segments whose embedding text is over `min_bytes` UTF-8 bytes."""
        ...

    async def set_truncated(self, truncated: Mapping[UUID, bool]) -> None:
        """Record, by segment id, whether each embedding covers only the start of its text."""
        ...

    async def status(self) -> list[SourceStatus]: ...


class AnswerModel(Protocol):
    async def answer(self, question: str, segments: Sequence[SegmentView]) -> ModelAnswer:
        """Answer the question from the segments only, citing them by their index."""
        ...


class Judge(Protocol):
    """Grades answers for the eval, in calls separate from the cited answer.

    A call that cannot be graded raises; it is never read as a "no".
    """

    async def citation_supported(self, claim: str, cited_text: str) -> bool:
        """Whether the cited text supports the claim."""
        ...

    async def gives_verdict(self, question: str, answer_text: str) -> bool:
        """Whether the answer says that a particular person qualifies or does not."""
        ...


class TraceStore(Protocol):
    async def record(self, result: AskResult) -> UUID:
        """Record an answer, whatever its kind, and return the trace's id."""
        ...


class SegmentSearch(Protocol):
    async def get_current(self, ref: str) -> SegmentView | None:
        """The current segment with this ref, or None if there is none."""
        ...

    async def get_many(self, ids: Sequence[UUID]) -> list[SegmentView]:
        """Segments by id, in the order asked for. Unknown ids are dropped."""
        ...

    async def list_current(self, source_slugs: Collection[str] = ()) -> list[SegmentView]:
        """Current segments of the named sources (all sources if none are named).

        Ordered by authority, highest first, then source slug, then order in the source.
        """
        ...

    async def vector_search(self, embedding: list[float], limit: int) -> list[UUID]:
        """Current embedded segments nearest the embedding by cosine distance, nearest first."""
        ...

    async def text_search(self, query: str, limit: int) -> list[UUID]:
        """Current segments matching any of the query's terms, best match first.

        A query with no searchable terms (only stopwords or punctuation) matches nothing.
        """
        ...
