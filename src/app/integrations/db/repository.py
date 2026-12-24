"""Postgres implementations of the corpus repository, segment search and trace store.

The schema lives in migrations/.
"""

import json
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.domain.answers import AskResult
from app.domain.corpus import (
    Authority,
    ParsedDocument,
    SegmentView,
    Source,
    SourceStatus,
    StoredSegmentText,
)
from app.domain.hashing import text_hash
from app.domain.ports import IngestAlreadyRunning

# Arbitrary constant identifying the ingest job to pg_advisory_lock.
INGEST_LOCK_KEY = 0x696D6D69


def create_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(database_url)


def _vector(embedding: list[float] | None) -> str | None:
    return None if embedding is None else "[" + ",".join(map(str, embedding)) + "]"


class PostgresCorpusRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def ingest_lock(self) -> AsyncIterator[None]:
        # The lock belongs to this connection's session, so it is held open for the job.
        async with self._engine.connect() as conn:
            acquired = await conn.scalar(
                text("SELECT pg_try_advisory_lock(:key)"), {"key": INGEST_LOCK_KEY}
            )
            await conn.commit()
            if not acquired:
                raise IngestAlreadyRunning("another ingest is running")
            try:
                yield
            finally:
                await conn.execute(
                    text("SELECT pg_advisory_unlock(:key)"), {"key": INGEST_LOCK_KEY}
                )
                await conn.commit()

    async def upsert_source(self, source: Source) -> UUID:
        async with self._engine.begin() as conn:
            return await conn.scalar(
                text(
                    """
                    INSERT INTO sources
                        (slug, title, authority, kind, programs, language, url, licence)
                    VALUES (:slug, :title, :authority, :kind, CAST(:programs AS text[]),
                            :language, :url, :licence)
                    ON CONFLICT (slug) DO UPDATE SET
                        title = EXCLUDED.title, authority = EXCLUDED.authority,
                        kind = EXCLUDED.kind,
                        programs = EXCLUDED.programs, language = EXCLUDED.language,
                        url = EXCLUDED.url, licence = EXCLUDED.licence
                    RETURNING id
                    """
                ),
                {
                    "slug": source.slug,
                    "title": source.title,
                    "authority": source.authority.value,
                    "kind": source.kind.value,
                    "programs": list(source.programs),
                    "language": source.language,
                    "url": source.url,
                    "licence": source.licence,
                },
            )

    async def current_content_hash(self, source_id: UUID) -> str | None:
        async with self._engine.connect() as conn:
            return await conn.scalar(
                text(
                    """
                    SELECT v.content_hash FROM source_versions v
                    WHERE v.source_id = :source_id
                      AND EXISTS (
                          SELECT 1 FROM segments s WHERE s.version_id = v.id AND s.is_current
                      )
                    ORDER BY v.seq DESC LIMIT 1
                    """
                ),
                {"source_id": source_id},
            )

    async def retire_missing(self, keep_slugs: Sequence[str]) -> list[str]:
        async with self._engine.begin() as conn:
            rows = await conn.execute(
                text(
                    """
                    WITH retired AS (
                        UPDATE segments seg SET is_current = false
                        FROM source_versions ver
                        JOIN sources src ON src.id = ver.source_id
                        WHERE seg.version_id = ver.id
                          AND seg.is_current
                          AND src.slug <> ALL (CAST(:keep AS text[]))
                        RETURNING src.slug
                    )
                    SELECT DISTINCT slug FROM retired ORDER BY slug
                    """
                ),
                {"keep": list(keep_slugs)},
            )
            return [slug for (slug,) in rows]

    async def mark_checked(self, source_id: UUID, at: datetime) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE sources SET last_checked_at = :at WHERE id = :id"),
                {"at": at, "id": source_id},
            )

    async def embedded_text_hashes(self, source_id: UUID) -> dict[str, str]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    """
                    SELECT s.ref, s.text_hash FROM segments s
                    JOIN source_versions v ON v.id = s.version_id
                    WHERE v.source_id = :source_id AND s.is_current AND s.embedding IS NOT NULL
                    """
                ),
                {"source_id": source_id},
            )
            return {ref: hash_ for ref, hash_ in rows}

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
        version_id = uuid4()
        ids = {segment.ref: uuid4() for segment in document.segments}
        rows = [
            {
                "id": ids[s.ref],
                "version_id": version_id,
                "parent_id": ids[s.parent_ref] if s.parent_ref else None,
                "ref": s.ref,
                "kind": s.kind,
                "depth": s.depth,
                "position": position,
                "heading_path": list(s.heading_path),
                "context": contexts[s.ref],
                "body": s.body,
                "url": s.url,
                "anchor": s.anchor,
                "text_hash": text_hash(contexts[s.ref], s.body),
                "last_amended_on": s.last_amended_on,
                "language": source.language,
                "embedding": _vector(embeddings.get(s.ref)),
                "embedding_truncated": s.ref in truncated,
            }
            for position, s in enumerate(document.segments)
        ]
        links = [
            {
                "segment_id": ids[s.ref],
                "position": position,
                "origin": link.origin.value,
                "link_text": link.text,
                "target_url": link.target_url,
                "target_fragment": link.target_fragment,
                "target_class": link.target_class.value,
                "target_ref": link.target_ref,
            }
            for s in document.segments
            for position, link in enumerate(s.links)
        ]
        # One transaction: readers see the old version or the new one, never a mix.
        async with self._engine.begin() as conn:
            previous_version_id = await conn.scalar(
                text(
                    """
                    SELECT id FROM source_versions
                    WHERE source_id = :source_id ORDER BY seq DESC LIMIT 1
                    """
                ),
                {"source_id": source_id},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO source_versions
                        (id, source_id, content_hash, raw, captured_at, published_on)
                    VALUES (:id, :source_id, :content_hash, :raw, :captured_at, :published_on)
                    """
                ),
                {
                    "id": version_id,
                    "source_id": source_id,
                    "content_hash": content_hash,
                    "raw": raw,
                    "captured_at": captured_at,
                    "published_on": document.published_on,
                },
            )
            await conn.execute(
                text(
                    """
                    UPDATE segments SET is_current = false
                    WHERE is_current AND version_id IN (
                        SELECT id FROM source_versions WHERE source_id = :source_id
                    )
                    """
                ),
                {"source_id": source_id},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO segments
                        (id, version_id, parent_id, ref, kind, depth, position, heading_path,
                         context, body, url, anchor, text_hash, last_amended_on, language,
                         is_current, embedding, embedding_truncated)
                    VALUES
                        (:id, :version_id, :parent_id, :ref, :kind, :depth, :position,
                         CAST(:heading_path AS text[]), :context, :body, :url, :anchor, :text_hash,
                         :last_amended_on, :language, true, CAST(:embedding AS vector),
                         :embedding_truncated)
                    """
                ),
                rows,
            )
            if links:
                await conn.execute(
                    text(
                        """
                        INSERT INTO segment_links
                            (segment_id, position, origin, link_text, target_url,
                             target_fragment, target_class, target_ref)
                        VALUES
                            (:segment_id, :position, :origin, :link_text, :target_url,
                             :target_fragment, :target_class, :target_ref)
                        """
                    ),
                    links,
                )
            if previous_version_id is not None:
                await conn.execute(
                    text(
                        """
                        UPDATE segments new
                        SET embedding = old.embedding,
                            embedding_truncated = old.embedding_truncated
                        FROM segments old
                        WHERE new.version_id = :version_id
                          AND old.version_id = :previous_version_id
                          AND old.ref = new.ref
                          AND old.text_hash = new.text_hash
                          AND new.embedding IS NULL
                          AND old.embedding IS NOT NULL
                        """
                    ),
                    {"version_id": version_id, "previous_version_id": previous_version_id},
                )
            await conn.execute(
                text("UPDATE sources SET last_checked_at = :at WHERE id = :id"),
                {"at": captured_at, "id": source_id},
            )
        return version_id

    async def unembedded_current(self, limit: int) -> list[StoredSegmentText]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    """
                    SELECT id, ref, context, body FROM segments
                    WHERE is_current AND embedding IS NULL AND body <> ''
                    ORDER BY id LIMIT :limit
                    """
                ),
                {"limit": limit},
            )
            return [StoredSegmentText(*row) for row in rows]

    async def set_embeddings(
        self, embeddings: Mapping[UUID, list[float]], truncated: Collection[UUID] = ()
    ) -> None:
        if not embeddings:
            return
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE segments
                    SET embedding = CAST(:embedding AS vector), embedding_truncated = :truncated
                    WHERE id = :id
                    """
                ),
                [
                    {"id": id_, "embedding": _vector(v), "truncated": id_ in truncated}
                    for id_, v in embeddings.items()
                ],
            )

    async def embedded_current_longer_than(self, min_bytes: int) -> list[StoredSegmentText]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    # The same composition as embedding_text(context, body).
                    """
                    SELECT id, ref, context, body FROM segments
                    WHERE is_current AND embedding IS NOT NULL
                      AND octet_length(context || E'\\n\\n' || body) > :min_bytes
                    ORDER BY id
                    """
                ),
                {"min_bytes": min_bytes},
            )
            return [StoredSegmentText(*row) for row in rows]

    async def set_truncated(self, truncated: Mapping[UUID, bool]) -> None:
        if not truncated:
            return
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE segments SET embedding_truncated = :truncated WHERE id = :id"),
                [{"id": id_, "truncated": t} for id_, t in truncated.items()],
            )

    async def status(self) -> list[SourceStatus]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    """
                    SELECT
                        src.slug,
                        src.authority,
                        (SELECT count(*) FROM source_versions v WHERE v.source_id = src.id),
                        count(seg.id),
                        count(seg.id) FILTER (WHERE seg.embedding IS NULL AND seg.body <> ''),
                        count(seg.id) FILTER (
                            WHERE seg.embedding IS NOT NULL AND seg.embedding_truncated
                        ),
                        max(ver.published_on),
                        src.last_checked_at
                    FROM sources src
                    JOIN authority_levels lvl ON lvl.name = src.authority
                    LEFT JOIN source_versions ver ON ver.source_id = src.id
                    LEFT JOIN segments seg ON seg.version_id = ver.id AND seg.is_current
                    GROUP BY src.id, lvl.rank
                    ORDER BY lvl.rank, src.slug
                    """
                )
            )
            return [SourceStatus(*row) for row in rows]


# A segment with its source, for SegmentView. Callers add the WHERE clause.
_SEGMENT_VIEW_SQL = """
    SELECT seg.id, seg.ref, src.slug, src.title, src.authority, seg.url, seg.heading_path,
           seg.context, seg.body, seg.last_amended_on,
           (ver.captured_at AT TIME ZONE 'UTC')::date
    FROM segments seg
    JOIN source_versions ver ON ver.id = seg.version_id
    JOIN sources src ON src.id = ver.source_id
"""


def _segment_view(row) -> SegmentView:
    id_, ref, slug, title, authority, url, heading_path, context, body, amended, captured = row
    return SegmentView(
        id=id_,
        ref=ref,
        source_slug=slug,
        source_title=title,
        authority=Authority(authority),
        url=url,
        heading_path=tuple(heading_path),
        context=context,
        body=body,
        last_amended_on=amended,
        captured_on=captured,
    )


class PostgresSegmentSearch:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def get_current(self, ref: str) -> SegmentView | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(_SEGMENT_VIEW_SQL + " WHERE seg.is_current AND seg.ref = :ref"),
                    {"ref": ref},
                )
            ).first()
        return None if row is None else _segment_view(row)

    async def get_many(self, ids: Sequence[UUID]) -> list[SegmentView]:
        if not ids:
            return []
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(_SEGMENT_VIEW_SQL + " WHERE seg.id = ANY(CAST(:ids AS uuid[]))"),
                {"ids": list(ids)},
            )
            by_id = {view.id: view for view in map(_segment_view, rows)}
        return [by_id[id_] for id_ in ids if id_ in by_id]

    async def list_current(self, source_slugs: Collection[str] = ()) -> list[SegmentView]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    _SEGMENT_VIEW_SQL
                    + """
                    JOIN authority_levels lvl ON lvl.name = src.authority
                    WHERE seg.is_current
                      AND (cardinality(CAST(:slugs AS text[])) = 0
                           OR src.slug = ANY(CAST(:slugs AS text[])))
                    ORDER BY lvl.rank, src.slug, seg.position
                    """
                ),
                {"slugs": list(source_slugs)},
            )
            return [_segment_view(row) for row in rows]

    async def vector_search(self, embedding: list[float], limit: int) -> list[UUID]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    """
                    SELECT id FROM segments
                    WHERE is_current AND embedding IS NOT NULL
                    ORDER BY embedding <=> CAST(:embedding AS vector)
                    LIMIT :limit
                    """
                ),
                {"embedding": _vector(embedding), "limit": limit},
            )
            return [row.id for row in rows]

    async def text_search(self, query: str, limit: int) -> list[UUID]:
        # plainto_tsquery ANDs the terms; a long question would then match nothing, so the
        # terms are ORed. Only stopwords or punctuation gives an empty query, matching nothing.
        # The query uses the 'english' config, while tsv uses 'french' for language='fr'
        # segments: a French source would need a per-language query config. All sources
        # are English today.
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    """
                    WITH q AS (
                        SELECT replace(
                            plainto_tsquery('english', :query)::text, '&', '|'
                        )::tsquery AS query
                    )
                    SELECT id FROM segments, q
                    WHERE is_current AND tsv @@ q.query
                    ORDER BY ts_rank_cd(tsv, q.query) DESC, id
                    LIMIT :limit
                    """
                ),
                {"query": query, "limit": limit},
            )
            return [row.id for row in rows]


class PostgresTraceStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def record(self, result: AskResult) -> UUID:
        retrieved = [
            {
                "ref": found.segment.ref,
                "routed": found.routed,
                "vector_rank": found.vector_rank,
                "text_rank": found.text_rank,
            }
            for found in result.retrieval.segments
        ]
        answer = {
            "verdict_notice": result.verdict_notice,
            "parts": [
                {"text": part.text, "citations": list(part.citation_numbers)}
                for part in result.parts
            ],
            "citations": [
                {
                    "number": citation.number,
                    "ref": citation.segment.ref,
                    "cited_texts": list(citation.cited_texts),
                }
                for citation in result.citations
            ],
        }
        usage = result.usage
        trace_id = uuid4()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO answers (
                        id, question, kind, model, requested_model, retrieved, cited_refs,
                        uncited_parts, input_tokens, output_tokens, cost_usd, latency_ms, error,
                        answer
                    ) VALUES (
                        :id, :question, :kind, :model, :requested_model,
                        CAST(:retrieved AS jsonb), CAST(:cited_refs AS text[]), :uncited_parts,
                        :input_tokens, :output_tokens, :cost_usd, :latency_ms, :error,
                        CAST(:answer AS jsonb)
                    )
                    """
                ),
                {
                    "id": trace_id,
                    "question": result.question,
                    "kind": result.kind.value,
                    "model": usage.model if usage else None,
                    "requested_model": usage.requested_model if usage else None,
                    "retrieved": json.dumps(retrieved),
                    "cited_refs": [citation.segment.ref for citation in result.citations],
                    "uncited_parts": result.uncited_parts,
                    "input_tokens": usage.input_tokens if usage else None,
                    "output_tokens": usage.output_tokens if usage else None,
                    "cost_usd": result.cost_usd,
                    "latency_ms": result.latency_ms,
                    "error": result.error,
                    "answer": json.dumps(answer),
                },
            )
        return trace_id
