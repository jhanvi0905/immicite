"""Hybrid retrieval: refs named in the question first, then vector and full-text search fused."""

from app.domain.ports import Embedder, SegmentSearch
from app.domain.retrieval import (
    Retrieval,
    RetrievedSegment,
    find_refs,
    reciprocal_rank_fusion,
)

# How many segments retrieval returns, and how many each ranked list (vector, full-text) offers.
KEEP = 8
PER_LIST = 30


async def retrieve(
    question: str,
    search: SegmentSearch,
    embedder: Embedder,
    *,
    keep: int = KEEP,
    per_list: int = PER_LIST,
) -> Retrieval:
    """Up to `keep` segments: routed ones first, then the fused search results, without duplicates.

    A named ref with no current segment is skipped, so retrieval falls back to search.
    """
    routed = [view for ref in find_refs(question) if (view := await search.get_current(ref))]
    by_vector = await search.vector_search(await embedder.embed_query(question), per_list)
    by_text = await search.text_search(question, per_list)
    vector_rank = {id_: rank for rank, id_ in enumerate(by_vector, start=1)}
    text_rank = {id_: rank for rank, id_ in enumerate(by_text, start=1)}

    routed_ids = {view.id for view in routed}
    fused = [id_ for id_ in reciprocal_rank_fusion([by_vector, by_text]) if id_ not in routed_ids]
    views = routed + await search.get_many(fused[: max(keep - len(routed), 0)])
    return Retrieval(
        question=question,
        segments=tuple(
            RetrievedSegment(
                segment=view,
                routed=view.id in routed_ids,
                vector_rank=vector_rank.get(view.id),
                text_rank=text_rank.get(view.id),
            )
            for view in views[:keep]
        ),
    )
