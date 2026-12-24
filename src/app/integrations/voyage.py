"""Voyage embeddings behind the Embedder port (ADR 0001)."""

from collections.abc import Callable, Sequence
from typing import Any, Literal

# Input tokens each model reads. Voyage embeds only the start of a longer input.
CONTEXT_TOKENS = {"voyage-3.5": 32_000}

# Voyage prepends this to every input embedded as a document, inside the same context.
DOCUMENT_PROMPT = "Represent the document for retrieval: "


class VoyageEmbedder:
    """Embeds segments as documents and questions as queries, at a fixed dimension.

    `client` is a `voyageai.AsyncClient`, built in the composition root. `count_tokens`
    counts a text's tokens for the model; by default it loads Voyage's tokenizer from
    Hugging Face (downloaded once, then cached) the first time a text could be over the limit.
    """

    def __init__(
        self,
        client: Any,
        model: str,
        dimensions: int,
        count_tokens: Callable[[str], int] | None = None,
    ) -> None:
        self._client = client
        self._model = model
        self._dimensions = dimensions
        if model not in CONTEXT_TOKENS:
            raise ValueError(f"no input token limit known for embedding model {model!r}")
        self._limit = CONTEXT_TOKENS[model]
        self._count_tokens = count_tokens

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._embed(list(texts), "document")

    async def embed_query(self, text: str) -> list[float]:
        [vector] = await self._embed([text], "query")
        return vector

    def truncated(self, texts: Sequence[str]) -> list[bool]:
        return [self._over_limit(DOCUMENT_PROMPT + text) for text in texts]

    def _over_limit(self, text: str) -> bool:
        # Every token covers at least one UTF-8 byte, so a short text needs no tokenizer.
        if len(text.encode()) <= self._limit:
            return False
        if self._count_tokens is None:
            self._count_tokens = _hugging_face_counter(self._model)
        return self._count_tokens(text) > self._limit

    async def _embed(
        self, texts: list[str], input_type: Literal["document", "query"]
    ) -> list[list[float]]:
        # Truncation is chosen, not left to the SDK default: an over-limit input is embedded
        # from its start rather than rejected, and `truncated` reports which inputs those are.
        result = await self._client.embed(
            texts,
            model=self._model,
            input_type=input_type,
            output_dimension=self._dimensions,
            truncation=True,
        )
        return result.embeddings


def _hugging_face_counter(model: str) -> Callable[[str], int]:
    # The SDK's own count_tokens calls a method tokenizers 1.0 removed, so load it directly.
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_pretrained(f"voyageai/{model}").compile()
    return lambda text: len(tokenizer.encode(text, truncation=None).ids)
