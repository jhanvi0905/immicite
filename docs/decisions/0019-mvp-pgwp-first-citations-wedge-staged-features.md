# 0019 · The MVP is cited Q&A on PGWP for practitioners; everything else is staged by trigger
Status: accepted, not yet built (amends 0015; settles the audience question in 0005)

## Context
The roadmap holds cited Q&A, research mode, a checklist with human review, change impact and
use by other AIs. Building them together would delay the one thing the product must prove:
that clause-level citations are right.

## Decision
- **The first user is a licensed practitioner using our own web app.** This settles the
  open audience question. ADR 0005's rule against verdicts still applies.
- **The wedge is cited Q&A.** The MVP is done when clause-level citations meet their targets:
  recall@5 ≥ 90%, supported citations ≥ 95%, correct refusals ≥ 90%.
- **Programs are added one at a time, starting with PGWP** (amends 0015's first three). The
  schema stays multi-program from day 1, so adding a program is content work, not a
  migration.
- **Q&A is a fixed workflow in framework-free code.** LangGraph arrives with research mode
  (ADR 0006).
- **Each later feature waits for an observable trigger:**
  | Feature | Trigger |
  | --- | --- |
  | Research mode | Q&A meets its targets, and multi-hop gold cases fail single-pass |
  | Checklist v1: practitioner approves or edits before output | Research mode meets its targets; pilot users ask for checklists |
  | Checklist v2: practitioner corrections feed evals | v1 in use with frequent corrections |
  | Checklist v3: agent asks for missing facts | v2 shows the missing facts are a small, predictable set |
  | Change impact L1: "what changed" clause diffs | First real change caught by versioning |
  | Change impact L2: re-check saved answers | L1 diffs measured correct |
  | Change impact L3: client files (PII) | L2 proven, plus a paying firm and a compliance review |
  | MCP server for other AIs | App pilot meets citation targets |
- **Ground truth is a gold set written by the founder** before retrieval is built, with 20%
  held out. A practitioner spot-checks it before any accuracy claim is made public.

## Alternatives considered
- MCP first: reaches users inside existing AI tools, but loses control of how citations are
  shown while citations are still unproven.
- A thin slice of all four capabilities: none of them would be good enough to test trust.
- Three programs first (0015): triples the eval work before the core is proven.

## Consequences
- Phases in the product brief are now gated by triggers, not ordered by intent alone.
- Most of ADRs 0013, 0014, 0016 and 0017 wait until after the MVP.
- One founder-written gold set is a known bias. It is mitigated, not removed.

## Open
- Whether reusing the current code fits the MVP layout or needs a rewrite (the next
  session's first task).
