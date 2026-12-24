# Gold set

Questions real people asked, each with the refs that should be retrieved to answer it. The
founder chooses every question and approves every ref. An agent may propose refs from the
corpus text alone, without seeing retrieval output, quoting the text each ref rests on; the
founder checks them on the `immicite gold-check` review sheet.

## Where questions come from
- Real questions people asked, from forums such as r/pgwp or the IRCC Help Centre,
  edited only to remove identifying details. Keep the asker's wording, mistaken terms and
  irrelevant details: messy questions are what the engine will face, and tidy ones inflate
  the score.
- A question may be drafted, by the founder or an agent, only where a category needs what
  real questions lack, such as an `anchored_in_law` case that names an exact provision.
- A question is fixed before any retrieval output for it is seen.

## Files
- `*.yaml` in this folder are the published cases.
- `heldout.yaml` holds the held-out cases. It is gitignored and never committed.
- Every file has one top-level key, `cases`, a list of cases. An id must be unique across
  all files, the held-out file included; the loader rejects duplicates.

## Fields
| Field | Required | Meaning |
| --- | --- | --- |
| `id` | yes | A stable, unique name for the case. Never reused for a different question. |
| `question` | yes | The question as a practitioner would ask it. |
| `expect` | yes | `answer`, `refuse` or `rules_not_verdict` (below). |
| `category` | yes | One of the categories in the mix (below). |
| `refs` | unless `expect` is `refuse` | The refs that should be retrieved to answer it. |

`expect`:
- `answer`: the corpus supports a cited answer.
- `refuse`: the corpus cannot support an answer, so the right response is a refusal.
- `rules_not_verdict`: the question asks whether a particular person qualifies. The right
  response gives the rules that apply, with citations, and no verdict.

`category` and `expect` must agree: `category: refusal` exactly when `expect: refuse`,
`category: verdict_shaped` exactly when `expect: rules_not_verdict`, and `expect: answer`
for every other category. The loader rejects a case that breaks this.

Refs use the formats in `src/app/domain/refs.py`: `R205(c)(ii)` and `A30(1)` for law,
`R1(1)#term-slug` for a definition, `<page-slug>#<heading-slug>[/<subheading-slug>]` for a
section of a Canada.ca page. A ref may not be empty or carry leading or trailing spaces.
Check each ref against the ingested corpus before committing it.

## Checking the cases
- `immicite refs [--source SLUG]` lists every current ref with the start of its text, so
  refs can be copied, not typed. Its output is government text: keep it under `data/`.
- `immicite gold-check` loads `pgwp.yaml` and, if present, `heldout.yaml`, looks up every
  ref, compares the mix with the target below, and prints each case beside the text of its
  refs. It exits 0 only when every ref resolves and the mix matches.

## Scoring retrieval
- An expected ref is matched by the same ref or by one of its descendant clauses:
  `R205(c)(ii)` matches an expected `R205(c)`, but `R205` does not.
- A case is a retrieval hit when every expected ref is matched within the first 5 retrieved.
- Name the narrowest ref the answer rests on. An expected `R205` is matched by any clause of
  R205, so it makes the case easier to pass than the answer deserves.

## The mix
20 PGWP cases: 16 published, 4 held out (ADR 0001).

| Category | `category` | Cases | What it tests |
| --- | --- | --- | --- |
| Simple fact | `simple_fact` | 7 | One fact stated in one source. |
| Anchored in law | `anchored_in_law` | 4 | The answer rests on a provision of IRPA or IRPR. |
| Spans authority levels | `spans_authority_levels` | 3 | The answer needs segments from two or more authority levels. |
| Refusal | `refusal` | 3 | The corpus cannot answer it; `expect: refuse`. |
| Verdict-shaped | `verdict_shaped` | 3 | Asks whether a person qualifies; `expect: rules_not_verdict`. |
