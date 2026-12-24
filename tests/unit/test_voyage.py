from dataclasses import dataclass

import pytest

from app.integrations.voyage import DOCUMENT_PROMPT, VoyageEmbedder


@dataclass
class _Result:
    embeddings: list[list[float]]


class StubVoyageClient:
    """Records each embed call as (texts, model, input_type, output_dimension, truncation)."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], str, str, int, bool]] = []

    async def embed(
        self,
        texts: list[str],
        *,
        model: str,
        input_type: str,
        output_dimension: int,
        truncation: bool,
    ) -> _Result:
        self.calls.append((list(texts), model, input_type, output_dimension, truncation))
        return _Result([[0.0] * output_dimension for _ in texts])


async def test_documents_are_embedded_as_documents_at_1024_dimensions():
    client = StubVoyageClient()
    vectors = await VoyageEmbedder(client, "voyage-3.5", 1024).embed(["a", "b"])
    assert client.calls == [(["a", "b"], "voyage-3.5", "document", 1024, True)]
    assert len(vectors) == 2


async def test_questions_are_embedded_as_queries():
    client = StubVoyageClient()
    vector = await VoyageEmbedder(client, "voyage-3.5", 1024).embed_query("q")
    assert client.calls == [(["q"], "voyage-3.5", "query", 1024, True)]
    assert len(vector) == 1024


def one_token_per_character(text: str) -> int:
    return len(text)


def test_only_a_text_over_the_32000_token_context_is_truncated():
    embedder = VoyageEmbedder(
        StubVoyageClient(), "voyage-3.5", 1024, count_tokens=one_token_per_character
    )
    # The document prompt Voyage prepends takes part of the context.
    prompt = len(DOCUMENT_PROMPT)

    flags = embedder.truncated(["short", "x" * (32_000 - prompt), "x" * (32_001 - prompt)])

    assert flags == [False, False, True]


def test_a_text_too_short_to_be_over_is_not_tokenized():
    def fail(text: str) -> int:
        raise AssertionError("tokenized a short text")

    embedder = VoyageEmbedder(StubVoyageClient(), "voyage-3.5", 1024, count_tokens=fail)

    assert embedder.truncated(["é" * 10_000]) == [False]


def test_an_unknown_model_is_rejected_by_name():
    with pytest.raises(ValueError, match="voyage-unknown"):
        VoyageEmbedder(StubVoyageClient(), "voyage-unknown", 1024)
