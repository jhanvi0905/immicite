---
name: write-adr
description: Record or update an architecture decision record in docs/decisions/. Use when a change makes a design decision, crosses a layer boundary, or alters or supersedes an accepted ADR.
---

# Write an ADR

A change to a layer boundary or an accepted decision ships with a new or updated ADR in the same pull request (CONTRIBUTING.md).

## Steps
1. **Read the related ADRs** in `docs/decisions/` and the matching section of `docs/architecture.md`. Decide: amend an existing ADR (small refinement), or write a new one that supersedes or amends it.
2. **Name the file** `NNNN-kebab-case-decision.md`, with `NNNN` one past the highest existing number.
3. **Write it in the house shape** (see `0001-prototype-first.md` for a model):

   ```markdown
   # NNNN · <The decision, stated as a sentence>
   Status: proposed | accepted | accepted, not yet built (supersedes NNNN; amends NNNN)

   ## Context
   ## Decision
   ## Alternatives considered
   ## Consequences
   ## Open
   ```

   The title states the decision itself ("Lists that need exact matching are lookup tables"), not a topic. Decision bullets bold the rule, then give the reason. Alternatives each get one line on why they lost.
4. **Cross-link both ways.** When superseding or amending, add a note to the older ADR's status line, and update the affected row or section in `docs/architecture.md` (Current / Planned / Open / Proposed labels).
5. A decision you are proposing for the user is `Status: proposed`. Only the user accepts it.

Done when the ADR exists, every ADR it touches points back to it, `docs/architecture.md` agrees with it, and the PR template's "Architecture decision" box can name it.
