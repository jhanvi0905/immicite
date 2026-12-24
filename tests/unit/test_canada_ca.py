import logging
from datetime import date

import pytest

from app.domain.corpus import Authority, LinkOrigin, Source, SourceKind, TargetClass
from app.domain.links import LinkResolver
from app.integrations.sources import canada_ca

# A synthetic page in the Canada.ca layout. The text is invented.
PAGE = b"""<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8"/>
<meta name="dcterms.title" content="Widget permit: Who can apply"/>
<meta name="dcterms.modified" title="W3CDTF" content="2026-01-26"/>
</head><body>
<header><h2>Language selection</h2></header>
<main property="mainContentOfPage" class="container">
  <div>
    <nav class="gc-subway"><h1 id="gc-document-nav">Widget permit</h1><ul><li>Apply</li></ul></nav>
    <h1 property="name" id="wb-cont">Who can apply</h1>
  </div>
  <p>Most widget owners need a permit.</p>
  <div><h2>On this page</h2><ul><li><a href="#s1">Requirements</a></li></ul></div>
  <div>
    <h2 id="s1">Requirements</h2>
    <p>You can apply if you</p>
    <ul>
      <li>own a <a href="/widgets.html">widget</a></li>
      <li>can pay for
        <ul><li>the fee</li><li>the inspection <strong>and</strong> the tag</li></ul>
      </li>
    </ul>
    <h3>Fees</h3>
    <table><tr><th>Type</th><th>Fee</th></tr><tr><td>Permit</td><td>$10</td></tr></table>
    <h4>Refunds</h4>
    <p>Fees are not refunded.</p>
    <h3 id="reduced">Fees</h3>
    <details><summary>Reduced fees</summary><p>Caf&eacute; owners pay half.</p></details>
  </div>
  <h2>Exemptions</h2>
  <h3>Toys</h3>
  <p>Toys need no permit under
    <a href="https://laws-lois.justice.gc.ca/eng/regulations/SOR-2002-227/section-205.html">subparagraph 205(c)(ii)</a>;
    see <a href="#s1">requirements</a>,
    the <a href="/en/immigration-refugees-citizenship/corporate/publications-manuals/operational-bulletins-manuals/temporary-residents/study-permits/assessing-conditions.html#leave">instructions</a>,
    <a href="https://www.education.gouv.qc.ca/en/">Quebec</a>
    or <a href="mailto:widgets@example.test">email us</a>.</p>
  <h2>Empty heading</h2>
  <div class="mwspagination"><nav><h2 class="wb-inv">Document navigation</h2></nav></div>
  <section class="pagedetails">
    <h2 class="wb-inv">Page details</h2>
    <div data-ajax-replace="/feedback.html"></div>
    <p>Date modified: 2026-01-26</p>
  </section>
</main>
<footer><h2>About this site</h2></footer>
</body></html>
"""

PAGE_URL = "https://www.canada.ca/en/immigration-refugees-citizenship/services/widget-permit.html"
PDI = "/en/immigration-refugees-citizenship/corporate/publications-manuals/operational-bulletins-manuals"
SOURCE = Source(
    title="Widget permit",
    authority=Authority.PUBLIC_GUIDANCE,
    kind=SourceKind.WEB_PAGE,
    url=PAGE_URL,
    licence="test",
)
RESOLVER = LinkResolver({"https://laws-lois.justice.gc.ca/eng/regulations/sor-2002-227/": "R"})


def parse(source, raw):
    return canada_ca.parse(source, raw, RESOLVER)


@pytest.fixture(scope="module")
def segments():
    return {s.ref: s for s in parse(SOURCE, PAGE).segments}


def test_the_page_is_cut_at_h2_and_h3_in_document_order():
    assert [(s.ref, s.kind, s.depth) for s in parse(SOURCE, PAGE).segments] == [
        ("ircc-services-widget-permit#intro", "intro", 0),
        ("ircc-services-widget-permit#requirements", "section", 0),
        ("ircc-services-widget-permit#requirements/fees", "subsection", 1),
        ("ircc-services-widget-permit#requirements/fees-2", "subsection", 1),
        ("ircc-services-widget-permit#exemptions", "section", 0),
        ("ircc-services-widget-permit#exemptions/toys", "subsection", 1),
    ]


def test_subsections_point_to_their_section(segments):
    assert (
        segments["ircc-services-widget-permit#requirements/fees"].parent_ref
        == "ircc-services-widget-permit#requirements"
    )
    assert segments["ircc-services-widget-permit#requirements"].parent_ref is None


def test_heading_path_starts_with_the_page_title(segments):
    assert segments["ircc-services-widget-permit#intro"].heading_path == ("Who can apply",)
    assert segments["ircc-services-widget-permit#exemptions/toys"].heading_path == (
        "Who can apply",
        "Exemptions",
        "Toys",
    )


def test_lists_become_indented_bullets_and_links_become_text(segments):
    assert segments["ircc-services-widget-permit#requirements"].body == (
        "You can apply if you\n"
        "- own a widget\n"
        "- can pay for\n"
        "  - the fee\n"
        "  - the inspection and the tag"
    )


def test_tables_and_lower_headings_stay_in_the_body(segments):
    assert segments["ircc-services-widget-permit#requirements/fees"].body == (
        "Type | Fee\nPermit | $10\nRefunds\nFees are not refunded."
    )
    assert segments["ircc-services-widget-permit#requirements/fees-2"].body == (
        "Reduced fees\nCafé owners pay half."
    )


def test_line_breaks_in_the_html_source_do_not_break_the_text(segments):
    assert segments["ircc-services-widget-permit#exemptions/toys"].body == (
        "Toys need no permit under subparagraph 205(c)(ii); see requirements, "
        "the instructions, Quebec or email us."
    )


def test_each_table_row_is_one_line_even_when_cells_hold_blocks():
    page = b"""<html><body><main><h2>Approval</h2>
    <table>
      <thead><tr>
        <th scope="col">Field</th>
        <th scope="col">Input</th>
      </tr></thead>
      <tbody>
        <tr>
          <td>Case type</td>
          <td>56 - Widget permit</td>
        </tr>
        <tr>
          <td>Duration</td>
          <td><p>Set by the instructions below.</p></td>
        </tr>
        <tr>
          <td>Fees</td>
          <td>
            <ul>
              <li>processing fee</li>
              <li>holder fee</li>
            </ul>
            <p>See the <a href="/fees.html">fee list</a>.</p>
          </td>
        </tr>
      </tbody>
    </table></main></body></html>"""
    approval = parse(SOURCE, page).segments[0]
    assert approval.body == (
        "Field | Input\n"
        "Case type | 56 - Widget permit\n"
        "Duration | Set by the instructions below.\n"
        "Fees | processing fee; holder fee; See the fee list."
    )
    assert [link.text for link in approval.links] == ["fee list"]


def test_a_lightbox_heading_stays_in_the_body_of_its_section():
    page = b"""<html><body><main><h2>Apply</h2>
    <ul><li>a valid card
      <section id="cards" class="mfp-hide modal-dialog modal-content overlay-def">
        <header class="modal-header"><h2 class="modal-title">Credit cards</h2></header>
        <div class="modal-body"><p>We accept Visa.</p></div>
      </section>
    </li></ul>
    <h3>Step 2: Read the guide</h3><p>Read it first.</p>
    </main></body></html>"""
    assert [(s.heading_path[1:], s.body) for s in parse(SOURCE, page).segments] == [
        (("Apply",), "- a valid card\nCredit cards\nWe accept Visa."),
        (("Apply", "Step 2: Read the guide"), "Read it first."),
    ]


def test_an_overlay_heading_neither_starts_nor_nests_a_segment():
    page = b"""<html><body><main><p>Apply online.</p>
    <section id="fee" class="wb-overlay modal-content overlay-def wb-popup-mid">
      <header class="modal-header"><h3 class="modal-title h2">Biometrics fee</h3></header>
      <div class="modal-body"><p>The fee is $85.</p></div>
    </section>
    <h2>Step 1</h2><p>Gather documents.</p>
    </main></body></html>"""
    assert [(s.heading_path[1:], s.body) for s in parse(SOURCE, page).segments] == [
        ((), "Apply online.\nBiometrics fee\nThe fee is $85."),
        (("Step 1",), "Gather documents."),
    ]


def test_a_dialog_heading_inside_a_table_cell_stays_on_its_row():
    page = b"""<html><body><main><h2>Fees</h2>
    <table>
      <tr><th>Fee</th><th>Amount</th></tr>
      <tr>
        <td>Biometrics
          <section id="bio" class="mfp-hide modal-dialog modal-content overlay-def">
            <header class="modal-header"><h2 class="modal-title">What biometrics are</h2></header>
            <div class="modal-body"><p>Fingerprints and a photo.</p></div>
          </section>
        </td>
        <td>$85</td>
      </tr>
    </table>
    <h3>Step 2</h3><p>Pay online.</p>
    </main></body></html>"""
    assert [(s.heading_path[1:], s.body) for s in parse(SOURCE, page).segments] == [
        (
            ("Fees",),
            "Fee | Amount\nBiometrics; What biometrics are; Fingerprints and a photo. | $85",
        ),
        (("Fees", "Step 2"), "Pay online."),
    ]


def test_page_furniture_is_left_out(segments):
    text = " ".join(s.body for s in segments.values())
    for furniture in ("Language selection", "Apply", "On this page", "Date modified", "About this"):
        assert furniture not in text
    assert segments["ircc-services-widget-permit#intro"].body == "Most widget owners need a permit."


def test_a_section_with_only_subsections_is_kept_and_an_empty_one_is_dropped(segments):
    assert segments["ircc-services-widget-permit#exemptions"].body == ""
    assert "ircc-services-widget-permit#empty-heading" not in segments


def test_every_segment_is_dated_from_the_page(segments):
    assert parse(SOURCE, PAGE).published_on == date(2026, 1, 26)
    assert {s.last_amended_on for s in segments.values()} == {date(2026, 1, 26)}


def test_urls_use_the_heading_anchor_when_there_is_one(segments):
    page = PAGE_URL
    assert segments["ircc-services-widget-permit#requirements"].url == page + "#s1"
    assert segments["ircc-services-widget-permit#requirements/fees-2"].url == page + "#reduced"
    # No id on the heading, and the intro: link to the page.
    assert segments["ircc-services-widget-permit#exemptions"].url == page
    assert segments["ircc-services-widget-permit#intro"].url == page


def test_the_heading_anchor_is_kept_for_incoming_links(segments):
    assert segments["ircc-services-widget-permit#requirements"].anchor == "s1"
    assert segments["ircc-services-widget-permit#exemptions"].anchor is None


def test_body_links_are_recorded_on_the_section_they_appear_in(segments):
    links = segments["ircc-services-widget-permit#exemptions/toys"].links
    assert [(link.target_class, link.target_ref, link.target_fragment) for link in links] == [
        # The address names the section; the link's words name the clause.
        (TargetClass.LAW, "R205(c)(ii)", None),
        (TargetClass.SAME_PAGE, "ircc-services-widget-permit", "s1"),
        # A page we do not hold still gets the slug it would have.
        (
            TargetClass.OFFICER_INSTRUCTIONS,
            "pdi-temporary-residents-study-permits-assessing-conditions",
            "leave",
        ),
        (TargetClass.EXTERNAL, None, None),
        # mailto: is not a web address, so it is not a link.
    ]
    assert {link.origin for link in links} == {LinkOrigin.HTML_LINK}
    assert links[0].text == "subparagraph 205(c)(ii)"
    assert links[0].target_url == (
        "https://laws-lois.justice.gc.ca/eng/regulations/sor-2002-227/section-205.html"
    )
    assert links[2].target_url == "https://canada.ca" + PDI + (
        "/temporary-residents/study-permits/assessing-conditions.html"
    )


def test_the_table_of_contents_and_menus_contribute_no_links(segments):
    targets = [link.target_url for s in segments.values() for link in s.links]
    # Only the "widget" body link and the five links above; the "On this page" entry is skipped.
    assert len(targets) == 5
    assert segments["ircc-services-widget-permit#requirements"].links[0].target_class == (
        TargetClass.GOVERNMENT
    )


def test_a_page_without_main_fails_loudly():
    with pytest.raises(ValueError, match="no <main>"):
        parse(SOURCE, b"<html><body><p>Access denied</p></body></html>")


def test_content_loaded_by_script_is_reported(caplog):
    page = PAGE.replace(b"<h2>Exemptions</h2>", b'<div data-ajax-replace="/x.html"></div>')
    with caplog.at_level(logging.WARNING):
        parse(SOURCE, page)
    assert "loaded by script" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        parse(SOURCE, PAGE)
    assert caplog.text == ""


# ---- Oversized tables become row groups (ADR 0002) ----
BUDGET = canada_ca.ROW_GROUP_BUDGET
ROWS_KIND = canada_ca.ROWS_KIND


def _rows(count, cells=lambda n: (f"{n:02d}.{n:04d}", f"Invented widget study area number {n}")):
    return "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in cells(n)) + "</tr>" for n in range(count)
    )


def _table_page(table_html, around=""):
    return f"""<html><body><main><h2>Codes</h2>
    <p>Find your code below.</p>{around}{table_html}<p>Then read the notes.</p>
    <h2>Next</h2><p>Then apply.</p></main></body></html>""".encode()


def test_an_oversized_table_is_split_into_row_groups_that_repeat_its_header():
    rows = 400  # about 20,000 characters of rows
    table = f"<table><thead><tr><th>Code</th><th>Area</th></tr></thead><tbody>{_rows(rows)}</tbody></table>"
    segments = parse(SOURCE, _table_page(table)).segments
    groups = [s for s in segments if s.kind == ROWS_KIND]

    assert len(groups) > 1
    assert all(s.parent_ref == "ircc-services-widget-permit#codes" for s in groups)
    assert all(s.depth == 1 for s in groups)
    assert all(s.body.startswith("Code | Area\n") for s in groups)
    assert all(len(s.body) <= BUDGET for s in groups)
    data_lines = [line for s in groups for line in s.body.split("\n")[1:]]
    assert data_lines == [
        f"{n:02d}.{n:04d} | Invented widget study area number {n}" for n in range(rows)
    ]
    # Row groups follow their section, before the next one.
    refs = [s.ref for s in segments]
    assert refs.index("ircc-services-widget-permit#next") == len(refs) - 1


def test_a_table_without_a_marked_header_repeats_no_row():
    # The first row looks like a header but is plain <td> cells, so it is treated as data.
    table = f"<table><tr><td>Code</td><td>Area</td></tr>{_rows(400)}</table>"
    groups = [s for s in parse(SOURCE, _table_page(table)).segments if s.kind == ROWS_KIND]

    assert len(groups) > 1
    assert groups[0].body.startswith("Code | Area\n00.0000 | ")
    assert not any(s.body.startswith("Code | Area") for s in groups[1:])
    assert sum(s.body.count("Code | Area") for s in groups) == 1


def test_a_leading_row_of_th_cells_is_a_marked_header():
    table = f"<table><tr><th>Code</th><th>Area</th></tr>{_rows(400)}</table>"
    groups = [s for s in parse(SOURCE, _table_page(table)).segments if s.kind == ROWS_KIND]
    assert len(groups) > 1
    assert all(s.body.startswith("Code | Area\n") for s in groups)


def test_a_small_table_stays_in_the_body_of_an_oversized_section():
    small = (
        "<table><tr><th>Fee</th><th>Amount</th></tr><tr><td>Permit</td><td>$10</td></tr></table>"
    )
    big = f"<table><thead><tr><th>Code</th><th>Area</th></tr></thead>{_rows(400)}</table>"
    segments = parse(SOURCE, _table_page(big, around=small)).segments
    codes = segments[0]

    assert codes.ref == "ircc-services-widget-permit#codes"
    assert "Fee | Amount\nPermit | $10" in codes.body
    assert all("Permit | $10" not in s.body for s in segments if s.kind == ROWS_KIND)


def test_a_section_under_the_budget_keeps_its_table_whole():
    table = f"<table><thead><tr><th>Code</th><th>Area</th></tr></thead>{_rows(20)}</table>"
    segments = parse(SOURCE, _table_page(table)).segments
    assert [s.kind for s in segments] == ["section", "section"]
    assert segments[0].body.count("Invented widget") == 20


def test_the_parent_keeps_the_caption_and_header_but_no_rows():
    table = (
        "<table><caption>Eligible codes</caption>"
        f"<thead><tr><th>Code</th><th>Area</th></tr></thead><tbody>{_rows(400)}</tbody></table>"
    )
    codes = parse(SOURCE, _table_page(table)).segments[0]
    assert codes.body == "Find your code below.\nEligible codes\nCode | Area\nThen read the notes."


def test_a_row_group_is_named_after_the_first_cell_of_its_first_row():
    table = f"<table><thead><tr><th>Code</th><th>Area</th></tr></thead>{_rows(400)}</table>"
    groups = [s for s in parse(SOURCE, _table_page(table)).segments if s.kind == ROWS_KIND]
    expected = [
        "ircc-services-widget-permit#codes/"
        + group.body.split("\n")[1].split(" | ")[0].replace(".", "-")
        for group in groups
    ]
    assert groups[0].ref == "ircc-services-widget-permit#codes/00-0000"
    assert [s.ref for s in groups] == expected


def test_row_groups_whose_first_cells_share_a_slug_get_their_position_number():
    # Every row starts with the same word, so every group would be named "same".
    same = _rows(400, cells=lambda n: ("Same", f"Invented widget study area number {n}"))
    groups = [
        s
        for s in parse(SOURCE, _table_page(f"<table>{same}</table>")).segments
        if s.kind == ROWS_KIND
    ]
    assert len(groups) >= 3
    assert [s.ref.split("/")[-1] for s in groups] == ["same"] + [
        f"same-{n}" for n in range(2, len(groups) + 1)
    ]


def test_links_in_split_rows_belong_to_their_row_group():
    rows = _rows(
        400, cells=lambda n: (f"{n:04d}", f'<a href="/area-{n}.html">Area {n}</a> invented text')
    )
    table = f'<table><thead><tr><th><a href="/codes.html">Code</a></th><th>Area</th></tr></thead>{rows}</table>'
    segments = parse(SOURCE, _table_page(table)).segments
    groups = [s for s in segments if s.kind == ROWS_KIND]
    assert [link.text for link in segments[0].links] == ["Code"]
    assert [link.text for s in groups for link in s.links] == [f"Area {n}" for n in range(400)]


def test_a_row_over_the_budget_is_kept_whole_in_its_own_group_and_reported(caplog):
    long_area = "invented " * (BUDGET // 9 + 10)

    def cells(n):
        return f"{n:04d}", long_area if n == 200 else f"Invented area number {n}"

    table = f"<table><thead><tr><th>Code</th><th>Area</th></tr></thead>{_rows(400, cells)}</table>"
    with caplog.at_level(logging.WARNING):
        groups = [s for s in parse(SOURCE, _table_page(table)).segments if s.kind == ROWS_KIND]

    oversized = [s for s in groups if len(s.body) > BUDGET]
    assert [s.body for s in oversized] == ["Code | Area\n0200 | " + long_area.strip()]
    assert all(len(s.body) <= BUDGET for s in groups if s not in oversized)
    assert oversized[0].ref == "ircc-services-widget-permit#codes/0200"
    assert "ircc-services-widget-permit#codes/0200" in caplog.text
    assert "budget" in caplog.text
