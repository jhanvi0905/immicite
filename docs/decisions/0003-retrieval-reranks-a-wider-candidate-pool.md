# 0003 · Retrieval reranks a wider candidate pool with a cross-encoder before keeping 8
Status: accepted, not yet built (amends 0001)

## Context
ADR 0001 kept retrieval to plain hybrid search and set a trigger: add a reranker or query
rewriting once expected refs reach the top 5 for under 80% of gold cases. The first baseline
(#33, `evals/results/latest.md`) scores 57%: 8 of the 14 published cases that have expected
refs. The 2 refusal cases have no refs and are not scored on retrieval.

A pool check placed every expected ref in the full vector and full-text rankings (top 100
of each), not just the 8 kept:

- **Three misses are ordering problems.** The ref is in today's 30 + 30 pool but ranked below
  5: `pgwp-before-certificate` (fused 16, vector 2), `pgwp-cost` (fused 5 and 10) and
  `pgwp-r186w-letter-expires` (fused 16, vector 8). A reranker can fix these.
- **Two misses need a wider pool.** A ref sits outside the 30 + 30 pool but inside 50 + 50:
  `pgwp-work-after-study-permit-expiry` (`apply#intro`, text 36) and
  `pgwp-transfer-from-india` (`transfers-between-educational-institutions`, vector 33).
- **One miss is out of reach.** `pgwp-ext-letter-keep-working` expects `R222(1)(a)`, which is
  in neither ranking's top 100. No reranker over search results can find it.

So reranking today's pool can reach at most 11 of 14 (79%), still under the target.
Reranking a 50 + 50 pool can reach at most 13 of 14 (93%), if the reranker orders perfectly.

The full-text ranking is weak. Its terms are ORed, so every question matches more than 100
segments. It ranks the expected ref lower than vector search in 12 of 14 cases, and it never
places a regulation segment in its top 100. Fusion pulls good vector results down:
`pgwp-before-certificate` falls from vector rank 2 to fused rank 16. One segment,
`eligibility#general-eligibility/distance-learning-from-outside-of-canada`, is in the top 5
for 10 of the 14 cases.

## Decision
- **Each ranked list offers 50 candidates, up from 30.** The pool check shows 30 leaves two
  reachable refs out. 50 matches the plan in `docs/architecture.md` §3.2.
- **A cross-encoder reranks every fused candidate, then retrieval keeps the top 8.** A
  cross-encoder reads the question and each segment together, so it can recover a ref that
  fusion buried (vector 2 → fused 16) and push down a segment that matches many questions
  only loosely. The pool is the union of both lists, at most 100 segments.
- **Model: Voyage `rerank-2.5`.** immicite already holds a Voyage key, client and retry
  setup for embeddings. The model name comes from `Settings`, like the other models.
- **Routed segments stay first and are not reranked.** A ref named in the question is the
  answer to "which segment"; the reranker orders the rest.
- **When the reranker fails, retrieval falls back to fused order and records it.** A failed
  rerank call must not fail the answer (`docs/architecture.md`, "Reranker unavailable").
  The trace records whether the rerank ran.
- **It is kept only if it scores higher.** `make eval ARGS=--retrieval-only` runs before and
  after, at the same corpus date; the reranker stays only if the hit rate rises (AGENTS.md).
  The report records the reranker model with the other settings.

## Alternatives considered
- **Rerank today's 30 + 30 pool:** caps at 79%, under the 80% target, by the pool check.
- **Query rewriting instead:** it is the other remedy ADR 0001 names, but it costs a model
  call and adds variance. It is the next step if `R222(1)(a)`-style misses persist.
- **Fix full-text ranking first:** worth doing (see Open), but it cannot fix the ordering
  misses where vector search already ranks the ref well and fusion drops it.
- **Vector search only, no fusion:** also 8 of 14 in the top 5, different cases; it trades
  misses rather than removing them.
- **An LLM as reranker (Claude Haiku scoring each candidate):** slower and dearer per query
  than a cross-encoder built for the task, with no expected gain at this size.
- **Reserve 2 of the 8 for Act and Regulations segments** (`docs/architecture.md` §3.2): not
  needed to meet the target. Revisit with the conflict cases ADR 0001 waits for.

## Consequences
- Each question costs one more API call (one rerank over up to 100 segments) and its latency.
  The trace already records latency; the eval report shows it from #36.
- Retrieval gains a `Reranker` port in `domain`, a Voyage implementation in `integrations`
  and a fake in `integrations/fakes.py`; services depend on the port only.
- With 14 scored cases, each case moves the hit rate by about 7 points. One run is a
  direction, not a verdict.

## Open
- Which list puts the `distance-learning-from-outside-of-canada` segment in nearly every
  top 5, and whether the reranker removes it.
- Full-text ranking: weigh terms (for example AND first, then OR) or normalise for segment
  length, measured on its own against this baseline.
- `pgwp-ext-letter-keep-working`: `R222(1)(a)` is in neither ranking's top 100. Query
  rewriting, or following links from the segments retrieved, are the candidates.
