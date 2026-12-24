from dataclasses import dataclass

from app.integrations.voyage import VoyageEmbedder


@dataclass
class _Result:
    embeddings: list[list[float]]


class StubVoyageClient:
    """Records each embed call as (texts, model, input_type, output_dimension)."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], str, str, int]] = []

    async def embed(
        self, texts: list[str], *, model: str, input_type: str, output_dimension: int
    ) -> _Result:
        self.calls.append((list(texts), model, input_type, output_dimension))
        return _Result([[0.0] * output_dimension for _ in texts])


async def test_documents_are_embedded_as_documents_at_1024_dimensions():
    client = StubVoyageClient()
    vectors = await VoyageEmbedder(client, "voyage-3.5", 1024).embed(["a", "b"])
    assert client.calls == [(["a", "b"], "voyage-3.5", "document", 1024)]
    assert len(vectors) == 2


async def test_questions_are_embedded_as_queries():
    client = StubVoyageClient()
    vector = await VoyageEmbedder(client, "voyage-3.5", 1024).embed_query("q")
    assert client.calls == [(["q"], "voyage-3.5", "query", 1024)]
    assert len(vector) == 1024
