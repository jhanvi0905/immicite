---
name: add-source
description: Add a law or Canada.ca page to the immicite corpus via sources.yaml and ingest it. Use when asked to add, pin or ingest a document, page or URL.
---

# Add a source

The corpus is the list in `sources.yaml` (ADR 0009; automation is planned in ADR 0013, and `sources.yaml` stays for law and hand-pinned sources). The file's header comment is the schema: read it first.

## Steps
1. **Pick the authority level.** It decides precedence, so it is never guessed. Officer instructions live under `.../corporate/publications-manuals/operational-bulletins-manuals/`; public guidance under `.../services/`. If the level is unclear, ask.
2. **Write the entry** in the matching section (`Law`, `Officer instructions`, `Public guidance`), copying a neighbour's shape:
   - `web_page`: `title`, `authority`, `kind`, `programs`, `url`, `licence`. No `slug`: it is derived from the URL (ADR 0012).
   - `law_xml`: also `slug`, `ref_prefix` and `web_url` (the reading site citations link to); `url` is the XML.
   - Reuse existing `programs` values (`study-permit`, `pgwp`, `express-entry`) when they fit.
3. **Get the slug.** For a page: `uv run python -c "from app.domain.refs import page_slug; print(page_slug('URL'))"`.
4. **Dry-run it:** `uv run immicite ingest --source SLUG --dry-run` fetches and parses, prints the segment count, and writes nothing. Ingest needs the database up (`docker compose up -d`, `uv run alembic upgrade head`).
5. **Ingest:** `uv run immicite ingest --source SLUG`, then `uv run immicite status` to confirm the segment count is sensible.
6. Run the `verify` skill.

Done when the entry is in `sources.yaml`, the ingest succeeded with a non-zero segment count, and checks pass.

## Rules
- Only URLs and metadata are committed, never government page text (`data/` is gitignored for local copies).
- Allowed hosts are canada.ca and laws-lois.justice.gc.ca. A page from another host needs a parser and a decision first: stop and ask.
- A page the Canada.ca parser cannot split sensibly (a failed parse or very few segments) is reported to the user, and the entry is left out.
