# 0002 · A segment over the embedding model's input limit is embedded truncated, and flagged
Status: proposed

## Context
Each segment is embedded as one text: its context line, then its body (ADR 0001). Voyage
`voyage-3.5` reads at most 32,000 tokens per input. One segment in the corpus is far over
that: `field-of-study#search-for-your-cip-code`, about 189 KB, the whole CIP code table.
With truncation on, which the Voyage SDK defaults to, the call succeeds but embeds only the
first 31,993 tokens. With truncation off, Voyage rejects the input. Until now immicite left
the choice to the SDK default and recorded nothing, so a vector covering only the start of
its segment looked like any other.

Full-text search still covers the whole body. Only the vector for the rest of the segment
is missing.

## Decision
- **Over-limit inputs are embedded truncated, not rejected.** `VoyageEmbedder` passes
  `truncation=True` explicitly, so the behaviour is a visible choice rather than an SDK
  default. A rejected input would leave the segment with no vector at all, and fail its
  whole batch.
- **Truncation is recorded, not hidden.** Each segment stores `embedding_truncated`.
  `immicite ingest` and `immicite embed` log a warning naming each truncated ref, and
  `immicite status` counts truncated segments per source. The flag depends only on the
  text, so `immicite embed` also sets it for segments embedded before it existed, without
  embedding them again.
- **Tokens are counted with Voyage's own tokenizer,** loaded from Hugging Face
  (`voyageai/voyage-3.5`) through the `tokenizers` dependency, and counted before the paid
  embedding call, so a tokenizer that cannot load costs nothing. A text of at most 32,000
  UTF-8 bytes is never tokenized, since every token covers at least one byte. The SDK's own
  `count_tokens` is not used: in voyageai 0.6.1 it calls `Tokenizer.no_truncation()`, which
  tokenizers 1.x removed.

## Alternatives considered
- **Split an oversized section into child segments** (refs `#section/1`, `#section/2`, …),
  each embedded whole: every part of the text gets a vector, but it changes what a segment
  and its ref are, and what a citation points to. Deferred until the gold set shows that
  truncated vectors hurt retrieval, per ADR 0001's rule that features wait for a trigger.
- **Turn truncation off and fail loudly:** the segment would have no vector and its batch
  would fail, which is worse for retrieval than a vector of its start.
- **Leave the SDK default and record nothing:** the current behaviour, invisible.

## Consequences
- A truncated segment is found by vector search only through its first 32,000 tokens; the
  rest is reachable through full-text search and exact-ref routing.
- The first token count downloads the tokenizer from Hugging Face; later runs use its cache.
  Without network or cache, an embed run that meets a long text stops before calling Voyage.
- Only `voyage-3.5` has a known limit. Another configured embedding model is rejected, by
  name, when the embedder is built, until its limit is added.

## Open
- Whether and how long page sections are split. `docs/architecture.md` keeps this as an open
  question ("how long page sections are split"); this decision does not close it.
- Queries are not checked for truncation.
