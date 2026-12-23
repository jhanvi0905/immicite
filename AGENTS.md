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
One skill per stage, so every session works the same way. Project skills win in their area.

| Stage | Skill |
| --- | --- |
| Shape a feature or decision | `mattpocock-skills:grill-with-docs`; record decisions with the project `write-adr` |
| Break work into tickets | GitHub issues, one per task, linked with native "blocked by" (see Issue tracker below) |
| Execute tickets | `superpowers:executing-plans`; parallel work only on file-disjoint tickets, each in its own worktree (`superpowers:using-git-worktrees`) |
| Write code | `superpowers:test-driven-development`: red test, then code, then green |
| Fix a bug | `superpowers:systematic-debugging` |
| Gate before every commit | project `verify`, then `superpowers:verification-before-completion` |
| Review a branch | `mattpocock-skills:code-review`, from a fresh context, against the ticket |
| Write the PR | `mattpocock-skills:pr` |
| Improve answer quality | change one thing, run `make eval`, keep it only if the scores rise |
| Fix a repeated agent mistake | update this file or a skill with `mattpocock-skills:writing-for-agents` |

- **One ticket, one fresh context.** The ticket is the spec: load this file, ADR 0001, `GLOSSARY.md` and the ticket.
- **Commit only on the founder's go-ahead**, with no AI attribution lines.
- **Gold cases are written by the founder.** Agents build the eval tooling and leave case questions and expected refs to the founder.
- Plans and strategy stay out of the repository: tickets and ADRs describe behaviour and decisions only.

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues on jhanvi0905/immicite, via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one root `GLOSSARY.md` (created when first needed) and ADRs in `docs/decisions/`. See `docs/agents/domain.md`.
