---
name: verify
description: Run immicite's CI checks locally (lint, format, layer boundaries, tests, no committed government text). Use before finishing any code change, before committing or opening a PR, or when asked to "run the checks".
---

# Verify

Run the same gates CI runs (`.github/workflows/ci.yml`), in this order, from the repo root:

1. `uv run ruff check`
2. `uv run ruff format --check` (run `uv run ruff format` to fix, then re-check)
3. `uv run lint-imports` (layer boundaries; contracts live in `pyproject.toml`)
4. `uv run pytest`
5. `test -z "$(git ls-files data)"` (government source text is never tracked)

Done when all five pass. Report each result; a failure is reported with its output, never summarised as passing.

## Gotchas
- **Integration tests skip silently without Postgres.** Locally, `tests/integration/` calls `pytest.skip` when the database is unreachable; in CI they fail. If pytest reports skips, start the database with `docker compose up -d` and rerun, or state plainly that integration tests were skipped.
- They use `TEST_DATABASE_URL` (default `.../immicite_test`), created on first run, so they never touch the dev database.
- A `lint-imports` failure means the change crossed a layer boundary. Fix the import direction (services depend on `app.domain` ports, never `app.integrations`) rather than editing the contract. Changing a contract needs an ADR: see the `write-adr` skill.
- Unit tests use fakes from `app/integrations/fakes.py` and block network access (`pytest-socket`). A new unit test that fetches a URL is a bug in the test.
