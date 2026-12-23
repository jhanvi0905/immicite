from datetime import date

from app.domain.corpus import (
    Authority,
    ParsedDocument,
    ParsedSegment,
    Source,
    SourceKind,
    embedding_text,
    segment_contexts,
)

SOURCE = Source(
    slug="irpr",
    title="Immigration and Refugee Protection Regulations",
    authority=Authority.REGULATIONS,
    kind=SourceKind.LAW_XML,
    url="https://example.test/irpr.xml",
    licence="test",
    ref_prefix="R",
    web_url="https://example.test/irpr/",
)
URL = "https://example.test/irpr/section-205.html"
HEADINGS = ("PART 11 — Workers", "Canadian interests")


def segment(ref: str, parent_ref: str | None, depth: int, body: str) -> ParsedSegment:
    return ParsedSegment(ref, parent_ref, "clause", depth, HEADINGS, body, URL, date(2020, 1, 1))


DOC = ParsedDocument(
    (
        segment("R205", None, 0, "A work permit may be issued if the work"),
        segment("R205(c)", "R205", 1, "is designated by the Minister as being work that"),
        segment(
            "R205(c)(ii)", "R205(c)", 2, "is related to a research, educational or training program"
        ),
    )
)


def test_context_names_source_headings_and_ref():
    lines = segment_contexts(SOURCE, DOC)["R205(c)(ii)"].splitlines()

    assert lines[0] == "Immigration and Refugee Protection Regulations"
    assert lines[1] == "PART 11 — Workers > Canadian interests"
    assert lines[2] == "R205(c)(ii)"


def test_context_carries_ancestor_lead_ins_root_first():
    lines = segment_contexts(SOURCE, DOC)["R205(c)(ii)"].splitlines()

    assert lines[3:] == [
        "A work permit may be issued if the work",
        "is designated by the Minister as being work that",
    ]


def test_a_root_segment_has_no_lead_ins():
    assert segment_contexts(SOURCE, DOC)["R205"].splitlines() == [
        "Immigration and Refugee Protection Regulations",
        "PART 11 — Workers > Canadian interests",
        "R205",
    ]


def test_long_lead_ins_are_cut_to_300_chars_with_an_ellipsis():
    doc = ParsedDocument(
        (segment("parent", None, 0, "x" * 1000), segment("child", "parent", 1, ""))
    )

    lead_in = segment_contexts(SOURCE, doc)["child"].splitlines()[3]

    assert lead_in == "x" * 300 + "…"


def test_a_short_lead_in_is_kept_whole():
    doc = ParsedDocument((segment("parent", None, 0, "x" * 300), segment("child", "parent", 1, "")))

    assert segment_contexts(SOURCE, doc)["child"].splitlines()[3] == "x" * 300


def test_empty_headings_and_empty_ancestors_add_no_lines():
    doc = ParsedDocument(
        (
            ParsedSegment("R1", None, "section", 0, (), "", URL),
            ParsedSegment("R1(1)", "R1", "subsection", 1, (), "Some text.", URL),
        )
    )

    assert segment_contexts(SOURCE, doc)["R1(1)"].splitlines() == [
        "Immigration and Refugee Protection Regulations",
        "R1(1)",
    ]


def test_embedding_text_puts_context_before_body():
    assert embedding_text("ctx", "body") == "ctx\n\nbody"
