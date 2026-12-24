# 0002 · An oversized table is split into row groups; any other over-limit segment is embedded truncated and flagged
Status: accepted

## Context
Each segment is embedded as one text: its context line, then its body (ADR 0001). Voyage
`voyage-3.5` reads at most 32,000 tokens per input. One segment in the corpus is far over
that: `field-of-study#search-for-your-cip-code`, about 189 KB, the whole CIP code table.
With truncation on, which the Voyage SDK defaults to, the call succeeds but embeds only the
first 31,993 tokens. With truncation off, Voyage rejects the input. Until #46 immicite left
the choice to the SDK default and recorded nothing, so a vector covering only the start of
its segment looked like any other. Two table-only pages (currently eligible CIP codes,
language results) were also left out of the corpus, because each parses into one segment.

Full-text search covers the whole body: Postgres keeps a code such as `11.0701` as one
token, so an exact code is found by keyword. What is lost is the vector for the rest of the
table, and a citation that can only point at the whole 189 KB section.

Published table-handling practice converges on one pattern: split a large table on row
boundaries and repeat its header in every piece (Unstructured and Docling by default,
RAGFlow, Google Document AI's layout parser). The best controlled study found row-level
chunks beat whole-table chunks for all five embedding models tested, and repeating the
header helped most of them (arXiv:2408.17008). No source recommends chunks near this size;
defaults run from a few hundred tokens to about 4k.

## Decision
- **An oversized table is split into row groups.** When a Canada.ca section is over the
  budget, each table in it that is itself over the budget is cut on row boundaries into
  child segments of kind `rows`, each up to about 6,000 characters of whole rows. Smaller
  tables stay in the parent's body. Every part of the table gets a vector, and a citation
  points at the rows it used.
- **The budget is counted in characters, not tokens.** About 6,000 characters is roughly
  1,500–2,000 tokens of English, well inside the model's limit, and keeps the page parser
  independent of the embedding vendor. The truncation flag below stays as the safety net.
- **Each row group repeats the table's header row,** but only when the table marks one
  (`<thead>`, or a row of `<th>` cells). No row is guessed to be a header, since a wrong
  guess would stamp a data row onto every group.
- **The parent keeps the text around the table, its caption and its header row, but no
  rows.** Each row is held once, so full-text search never finds the same row twice.
- **A row group's ref is the parent ref, `/`, and a slug of the first cell of its first
  row:** `#search-for-your-cip-code/agriculture-and-agri-food` (the CIP table's first
  column is the field-of-study category, not the code). It is generic, and it stays stable
  when rows are added elsewhere, where a position number would renumber every later group.
  When two groups would get the same slug, the later one adds its position among the
  table's row groups: `#search-for-your-cip-code/education-3`. Since `/` already marks a
  child ref, a gold case expecting the parent ref passes when retrieval returns a row group.
- **Only the Canada.ca parser splits tables.** No law segment comes near the budget (the
  largest, IRPR Schedule 2, is about 10 KB). The Justice Laws parser adopts the same rule if
  one ever does.
- **Any other over-limit input is embedded truncated, not rejected.** `VoyageEmbedder`
  passes `truncation=True` explicitly, so the behaviour is a visible choice rather than an
  SDK default. Prose has no clean split point, and a rejected input would leave the segment
  with no vector at all and fail its whole batch.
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
- **This is a corpus fix, not retrieval machinery.** ADR 0001's triggers for adding
  retrieval features (reranking, query rewriting, agentic retrieval) are untouched.

## Alternatives considered
- **Wait for the gold set before splitting:** the lost text and the whole-table citation
  are already known, and the same splitter brings in two pages the gold set needs.
- **Several vectors for one segment:** keeps the ref, but retrieval would still hand the
  answer step the whole 189 KB section, too costly and too coarse to cite.
- **Embed an LLM summary of the table and answer from the raw table:** no published
  measurement supports it, and it adds a model call to ingest.
- **Treat the table as structured data (exact lookup or text-to-SQL):** suits code lookups,
  which full-text search already handles, and is narrower than splitting.
- **Count the budget in tokens:** exact, but couples the page parser to the embedder.
- **Position-number refs (`/1`, `/2`):** simpler, but a row added near the top renumbers
  every later group.
- **Split oversized prose on paragraphs too:** no corpus section needs it, and prose has no
  clean boundary.
- **Turn truncation off and fail loudly:** with prose still able to exceed the limit, a
  segment would have no vector and its batch would fail.

## Consequences
- The CIP section and the two table-only pages become row groups, each embedded whole.
  Their pages must be ingested and embedded again once the splitter lands.
- A new segment kind, `rows`, and a glossary term, row group.
- A truncated prose segment is found by vector search only through its first 32,000
  tokens; the rest is reachable through full-text search and exact-ref routing.
- The first token count downloads the tokenizer from Hugging Face; later runs use its cache.
  Without network or cache, an embed run that meets a long text stops before calling Voyage.
- Only `voyage-3.5` has a known limit. Another configured embedding model is rejected, by
  name, when the embedder is built, until its limit is added.

## Open
- How long prose sections are split, should one ever exceed the limit.
- Queries are not checked for truncation.
