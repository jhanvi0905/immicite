# 0001 · v0.1 is a small, measured, cited RAG over PGWP; everything else waits for a trigger
Status: accepted, not yet built (supersedes the earlier ADRs 0001–0019, kept in git history; retrieval amended by 0003)

## Context
Ingestion works: IRPA and IRPR are parsed down to subclause, a starter set of Canada.ca pages
is parsed into sections, and every segment has a stable ref, a version and its outgoing links.
Nothing answers a question yet. Meanwhile the decision record grew to 19 ADRs covering a
knowledge graph, readiness levels, automated nightly ingestion, lookup tables, research mode
and more. The documents were pulling scope faster than the code could follow. The project
needs one working, measured RAG before any of that is worth deciding.

The repository is public. Its first audience is people judging the work from the README,
then developers who clone it, then practitioners who contribute gold cases or report a wrong
citation.

## Decision
- **v0.1 answers PGWP questions from the corpus already ingested,** plus two or three more
  PGWP pages. Study permit and Express Entry pages stay in the database but are not promised.
- **Five behaviours, no more.** Every claim cites a segment; each citation shows its authority
  level, title, date and official link; unsupported questions are refused with what was
  searched; exact refs such as `R205(c)` go straight to their segment; no verdicts on whether a
  person qualifies. Conflicts between levels are shown (both cited), not resolved by rule.
- **Keep the ingestion and one Postgres with pgvector.** Vectors, full text and versions stay
  in one store. A separate vector database adds syncing for no gain at about 20k segments.
- **Context comes from the document's structure.** Each segment gets a context line built
  from its source title, heading path, ref and its parents' lead-in text. It is embedded and
  full-text indexed with the body, which is contextual retrieval done deterministically.
  Model-written context is an experiment measured against it.
- **Retrieval is plain hybrid search.** Exact-ref routing, then vector top 30 and full-text
  top 30 fused by reciprocal rank fusion, keeping 8. No reranker or query rewriting until the
  gold set shows they are needed.
- **Answers use Claude's built-in citations.** Segments go in as search results; each answer
  span names the segment it cites and quotes the exact text. Each segment is one
  `search_result` block (official URL as source, ref, authority, source title and date as
  title, context then body as its text blocks) with citations enabled; each cited span comes
  back as a `search_result_location` whose `search_result_index` is the segment's position.
  An answer with no citations is turned into a refusal in code. Models: Sonnet 5.5 for
  answers, Haiku 5.5 for judging, Voyage `voyage-3.5` at 1,024 dimensions for embeddings.
  The answer model is configuration.
- **Every answer is traced:** retrieved refs and ranks, cited refs, model, tokens, cost and
  latency, so a retrieval miss can be told from a generation miss.
- **Quality is measured on a gold set written by the founder** before retrieval is built:
  20 PGWP questions, 16 published and 4 held out of the repository. Evals run by hand, not in
  CI; the report and the README results table are committed, with refs and scores only.
- **The frontend is one page** (Vite, React, TypeScript, Tailwind, shadcn/ui, served by
  FastAPI) designed to show the five behaviours: citation chips, a source panel with the cited
  span highlighted, authority badges, an "as of" strip, a refusal card and a retrieval trace.
  It does not imitate Canada.ca. Eval results live in the README, not the app.
- **Everything runs locally, built to be deployable:** configuration from the environment,
  one container, ingestion as a command a scheduler can run.
- **Each later feature waits for an observable trigger:**
  | Feature | Trigger |
  | --- | --- |
  | MCP server | v0.1 published with its results table |
  | Deployment with guardrails (managed Postgres, one container, weekly ingest, rate limit, spend cap, public demo) | v0.1 meets its targets |
  | Reranker or query rewriting | Expected refs in the top 5 for under 80% of gold cases |
  | Model-written context | Baseline measured; kept only if it scores higher |
  | Similarity threshold for refusal | Refusal cases show answers that should have been refused |
  | Rule for which authority level governs | A practitioner confirms the order, and conflict cases exist in the gold set |
  | More programs | PGWP meets its targets; one program at a time |
  | Justice Laws parser as its own package | Someone asks to use it on its own |
  | Research mode, checklist, change detection, nightly ingestion, lookup tables, French | Demand from pilot practitioners, after deployment |

## Alternatives considered
- Start over with a vector database (Chroma, LanceDB, Pinecone): a second store to keep in
  sync with the versioned corpus, for no gain at this size.
- Keep the 19-ADR roadmap and build toward it: the documents had outrun the code, and none of
  it could be judged without a working answer path.
- Model-written context first: costs a model call per segment and is not reproducible; our
  segments already carry the structure it would describe.
- `document` blocks with custom content for citations: they cite as well, but
  `search_result` blocks are made for retrieved passages, carry the URL as their source, and
  number results across the request, which maps straight back to the segments sent.
- JSON output with refs checked in code: works, but citations then cannot quote the exact
  span, and the API refuses citations and structured output together.
- Host from day one: hosting proves nothing about retrieval quality and adds cost before the
  numbers are good.
- An Evals page in the app: the people who care about eval numbers read the README.

## Consequences
- The brief and `docs/architecture.md` describe more than v0.1. Both are trimmed to the
  vision plus this scope as part of the v0.1 docs work.
- The local database must be recreated once after the context migration, since contexts are
  computed at ingest.
- A founder-written gold set is a known bias, mitigated by the held-out cases and a
  practitioner spot-check before any public accuracy claim.
- Without a governing-level rule, the answer shows a conflict but does not settle it.

## Open
- Which two or three PGWP pages to add.
