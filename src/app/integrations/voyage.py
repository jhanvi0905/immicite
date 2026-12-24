"""Voyage embeddings behind the Embedder port (ADR 0001)."""

from collections.abc import Sequence
from typing import Any, Literal


class VoyageEmbedder:
    """Embeds segments as documents and questions as queries, at a fixed dimension.

    `client` is a `voyageai.AsyncClient`, built in the composition root.
    """

    def __init__(self, client: Any, model: str, dimensions: int) -> None:
        self._client = client
        self._model = model
        self._dimensions = dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._embed(list(texts), "document")

    async def embed_query(self, text: str) -> list[float]:
        [vector] = await self._embed([text], "query")
        return vector

    async def _embed(
        self, texts: list[str], input_type: Literal["document", "query"]
    ) -> list[list[float]]:
        result = await self._client.embed(
            texts, model=self._model, input_type=input_type, output_dimension=self._dimensions
        )
        return result.embeddings
