# 0018 · Models are Anthropic Claude and Voyage; hosting is free tier
Status: accepted, not yet built (supersedes 0004; amends 0008)

## Context
There is no Azure subscription. ADR 0004 put development, evals and deployment on Azure
Foundry models with Entra sign-in, and the architecture planned Azure Database for
PostgreSQL and Container Apps. No code depends on Azure; only docs and `.env.example` do.
The MVP needs shareable access for a handful of pilot practitioners at near-zero fixed cost.

## Decision
- **Answers use Claude Sonnet 5.5 (`claude-sonnet-5-5`); query rewriting and eval judging use
  Haiku 5.5 (`claude-haiku-5-5`).** Each role gets the cheapest model that passes its evals.
- **Embeddings use Voyage `voyage-3.5` at 1,024 dimensions.** That matches ADR 0001, so no
  migration is needed.
- **Access is by API key** (`ANTHROPIC_API_KEY`, `VOYAGE_API_KEY`) from `.env` locally and from
  CI secrets in the eval job. Keys are never committed.
- **Development stays local:** Postgres + pgvector in a container. Tests use fakes and no
  network, unchanged from 0004.
- **The pilot deploys to free tiers:** Neon Postgres (pgvector) plus one FastAPI service on
  Render or Fly that serves the API and the UI. Cold starts are acceptable.
- **Corpus snapshots go to any private object store** (amends 0008). The choice is deferred
  until the eval job is built.

## Alternatives considered
- OpenAI only: one key for both roles, but no stronger fit for cited answers.
- A generic OpenAI-compatible endpoint: flexible, but it adds a configuration layer before
  any second provider is needed.
- Local models: too heavy for the 8 GB development laptop (unchanged from 0004).
- Paid managed cloud: unjustified before the pilot proves demand.

## Consequences
- Development and published scores share one set of models.
- Development needs network access and two API keys; no cloud sign-in.
- Model calls are paid per use, and the daily spend cap still applies.
- A free-tier database limits corpus size and compute. Moving to paid tiers is a hosting
  change, not a code change.

## Open
- Render or Fly.
- Which object store holds snapshots.
