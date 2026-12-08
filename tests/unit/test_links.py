import pytest

from app.domain.links import LinkResolver

REGS = "https://laws-lois.justice.gc.ca/eng/regulations/sor-2002-227/"
RESOLVER = LinkResolver({REGS: "R"})
PAGE_URL = "https://www.canada.ca/en/immigration-refugees-citizenship/services/widget-permit.html"


@pytest.mark.parametrize(
    ("section", "text", "ref"),
    [
        # The words may carry the law's own prefix before the number.
        ("186", "paragraph R186(w)", "R186(w)"),
        ("220.1", "subsection R220.1(1)", "R220.1(1)"),
        ("186", "subparagraph 186(c)(ii)", "R186(c)(ii)"),
        # Another law's prefix, or a longer number, names something else.
        ("186", "paragraph A186(w)", "R186"),
        ("186", "paragraph R1186(w)", "R186"),
        ("186", "paragraph 1186(w)", "R186"),
    ],
)
def test_a_law_link_takes_its_clause_from_the_link_words(section, text, ref):
    link = RESOLVER.html_link(PAGE_URL, f"{REGS}section-{section}.html", text)
    assert link is not None
    assert link.target_ref == ref
