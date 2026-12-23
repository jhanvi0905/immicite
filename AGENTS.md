# AGENTS.md

Current direction: ADR 0001 (`docs/decisions/0001-prototype-first.md`), the v0.1 scope. Read it before planning work. Where the product brief or `docs/architecture.md` describe more than v0.1, ADR 0001 wins.

Project skills live in `.claude/skills/<name>/SKILL.md` (Claude Code and Cursor both read this folder). Before a task one covers, read it: `verify` (checks before finishing), `add-source` (corpus entries), `write-adr` (design decisions), `add-migration` (schema changes).

## Before changing code
- Read the relevant code, tests, and documentation before editing.
- Check `docs/decisions/` when a task touches an established design decision.
- Surface assumptions that could change the behavior or scope. Ask when a wrong assumption would create material rework; otherwise make a small, reversible choice and report it.

## While changing code
- Solve the requested problem with the smallest clear, complete change.
- Prefer existing patterns and helpers. Avoid speculative abstractions, extra features, and unrelated cleanup.
- Keep the code easy for another developer to understand; shorter or cleverer is not automatically better.
- Preserve documented boundaries and accepted decisions. If a task appears to require changing one, explain the tradeoff and propose the decision update.

## Before finishing
- Check the change against the stated acceptance criteria, including relevant failure cases.
- Run the checks appropriate to the files and behavior changed.
- Report what changed, what you verified, and anything that remains uncertain.

## Workflow
Two layers per milestone: **tickets** on GitHub are the contract (what, in what order, done or not; status lives only there). A local **plan** is the briefing (interfaces, files, the seams to test); plans stay out of the repository. One skill per stage; project skills win in their area.

| Stage | Skill |
| --- | --- |
| Shape a feature, settle language | `mattpocock-skills:grill-with-docs`; record decisions with the project `write-adr` |
| Brief the work | `superpowers:writing-plans`, saved locally; each task names its seams (the public interfaces its tests use) |
| Make tickets | `mattpocock-skills:to-tickets` from the plan: vertical slices, native "blocked by", one ticket per plan task |
| Run a milestone | `mattpocock-skills:implement-spec` on the parent issue: work the frontier, one worktree per ticket, one integration branch |
| Build a ticket | `mattpocock-skills:tdd` at the plan task's seams, one test at a time: red, then green |
| Fix a bug | `superpowers:systematic-debugging` |
| Gate before every commit | project `verify`, then `superpowers:verification-before-completion` |
| Review | `mattpocock-skills:code-review` from a fresh context after each ticket, against the ticket |
| Write the PR | `mattpocock-skills:pr` |
| Close a milestone | `mattpocock-skills:retro`; fold its lessons into this file or a skill with `mattpocock-skills:writing-for-agents` |
| Founder-only steps | `mattpocock-skills:wizard` |
| Incoming issues | `mattpocock-skills:triage` |
| Hand over a long session | `mattpocock-skills:handoff` |
| Improve answer quality | change one thing, run `make eval`, keep it only if the scores rise |

- **One ticket, one fresh context.** An implementer loads this file, ADR 0001, `GLOSSARY.md`, its ticket and its plan task.
- **Seams are agreed before dispatch** (in the plan and the ticket), so background implementers run `tdd` without stopping to ask.
- **Close each ticket when its work merges into the integration branch,** with a comment linking the commit, so the tickets it blocks move onto the frontier.
- **Run at most three implementers at once,** on tickets that touch different files.
- **A milestone is done** when its tickets are closed and its exit criteria are met (for v0.1, the eval targets in ADR 0001). Then: retro, integration PR, merge, close the milestone. A version ends with a tag and a release whose notes carry the eval results.
- **Commit only on the founder's go-ahead,** with no AI attribution lines.
- **Gold cases are written by the founder.** Agents build the eval tooling and leave case questions and expected refs to the founder.
- Tickets and ADRs describe behaviour and decisions; plans and strategy stay out of the repository.

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues on jhanvi0905/immicite, via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one root `GLOSSARY.md` (created when first needed) and ADRs in `docs/decisions/`. See `docs/agents/domain.md`.
