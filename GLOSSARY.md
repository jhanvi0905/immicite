# immicite

Cited answers on Canadian immigration rules, drawn from official law and IRCC sources.

## Corpus

**Source**:
One official document the corpus holds: a law (such as IRPA or IRPR) or a single Canada.ca page.
_Avoid_: Document, page (when meaning any source)

**Segment**:
The smallest addressable piece of a source: a provision of law down to its subclause, or a section of a page. The unit that is retrieved and cited.
_Avoid_: Chunk, passage, clause (when meaning any segment)

**Row group**:
A segment holding a run of whole rows cut from a table too large to embed as one, with the table's header row repeated. Its ref is the section's ref, `/`, and a slug of its first cell (ADR 0002).
_Avoid_: Table chunk

**Ref**:
The stable name of a segment, such as `R205(c)(ii)` for law or a page slug with a section for pages. It stays the same across versions.
_Avoid_: ID, key, anchor

**Authority level**:
How much legal weight a source carries: Act, Regulations, ministerial instructions and public policies, officer instructions, public guidance, highest first.
_Avoid_: Priority, source type

## Answers

**Citation**:
A link from a claim in an answer to the segment that supports it, shown with the segment's authority level, title, date and official link.
_Avoid_: Reference, source (when meaning a citation)

**Refusal**:
An answer that declines to answer because the retrieved segments do not support one, and says what was searched for.
_Avoid_: Fallback, "I don't know"

**Verdict**:
A statement that a particular person qualifies or does not. The product never gives one.
_Avoid_: Eligibility decision, assessment

**Gold set**:
Questions written by hand before retrieval was built, each with the refs that should be retrieved to answer it.
_Avoid_: Test set, benchmark
