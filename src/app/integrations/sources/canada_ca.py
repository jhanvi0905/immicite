"""Parser for Canada.ca pages: IRCC public guidance and program delivery instructions."""

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import NamedTuple

from lxml import html

from app.domain.corpus import ParsedDocument, ParsedLink, ParsedSegment, Source
from app.domain.links import LinkResolver
from app.domain.refs import PAGE_INTRO_SLUG, page_ref, slugify

logger = logging.getLogger(__name__)

# Headings that start a segment, and how deep each one nests. Lower headings stay in the body.
HEADING_DEPTH = {"h2": 0, "h3": 1}
KIND = {0: "section", 1: "subsection"}
SKIPPED_TAGS = {"nav", "script", "style", "noscript", "template", "form", "button", "h1"}
# Page furniture inside <main>: invisible headings, the pager, and the "Page details" footer.
SKIPPED_CLASSES = {"wb-inv", "pagedetails", "mwspagination", "gc-subway"}
# Pop-up dialogs from the Web Experience Toolkit: lightboxes and overlays. Their headings are body text.
DIALOG_CLASSES = {"mfp-hide", "modal-dialog", "wb-overlay"}
BLOCK_TAGS = {
    "p", "div", "section", "article", "ul", "ol", "table", "tr", "details", "summary", "dl",
    "dt", "dd", "h4", "h5", "h6", "blockquote", "figure", "figcaption", "caption", "br", "pre",
}  # fmt: skip
CELL_TAGS = {"td", "th"}
TABLE_OF_CONTENTS = "on this page"
# Characters of text a section holds before its large tables are cut into row groups (ADR 0002).
ROW_GROUP_BUDGET = 6000
ROWS_KIND = "rows"


class _Mark(NamedTuple):
    """How many parts and links a section held when a row began."""

    parts: int
    links: int


@dataclass
class _Row:
    """One table row: the positions of its text and links in its section's parts and links."""

    parts: range
    links: range
    is_header: bool

    def text(self, section: "_Section") -> str:
        return _clean(section.parts[self.parts.start : self.parts.stop])

    def link_items(self, section: "_Section") -> list[ParsedLink]:
        return section.links[self.links.start : self.links.stop]


@dataclass
class _Table:
    element: html.HtmlElement
    start: int
    end: int = 0
    rows: list[_Row] = field(default_factory=list)


@dataclass
class _Section:
    ref: str
    parent_ref: str | None
    kind: str
    depth: int
    slugs: tuple[str, ...]
    heading_path: tuple[str, ...]
    url: str
    anchor: str | None
    parts: list[str] = field(default_factory=list)
    links: list[ParsedLink] = field(default_factory=list)
    has_children: bool = False
    tables: list[_Table] = field(default_factory=list)


def parse(source: Source, raw: bytes, resolver: LinkResolver) -> ParsedDocument:
    document = html.document_fromstring(raw, parser=html.HTMLParser(encoding="utf-8"))
    main = document.find(".//main")
    if main is None:
        raise ValueError("page has no <main> element")
    modified = document.xpath("string(//meta[@name='dcterms.modified']/@content)")
    modified_on = date.fromisoformat(modified) if modified else None

    builder = _Builder(source.slug, source.url, _title(document, source), resolver)
    builder.walk(main)
    builder.split_tables()
    if builder.has_ajax_content:
        logger.warning("%s: part of the page is loaded by script and was not captured", source.slug)

    segments = tuple(
        ParsedSegment(
            ref=section.ref,
            parent_ref=section.parent_ref,
            kind=section.kind,
            depth=section.depth,
            heading_path=section.heading_path,
            body=_clean(section.parts),
            url=section.url,
            last_amended_on=modified_on,
            anchor=section.anchor,
            links=tuple(section.links),
        )
        for section in builder.sections
    )
    # A heading with neither text nor subsections gives nothing to cite.
    kept = tuple(
        segment
        for segment, section in zip(segments, builder.sections, strict=True)
        if segment.body or section.has_children
    )
    return ParsedDocument(kept, modified_on)


def _title(document: html.HtmlElement, source: Source) -> str:
    for heading in document.xpath("//main//h1[@property='name']"):
        if text := _inline(heading):
            return text
    return document.xpath("string(//meta[@name='dcterms.title']/@content)").strip() or source.title


class _Builder:
    """Walks <main> in document order, cutting a new section at each h2 and h3."""

    def __init__(self, source_slug: str, page_url: str, title: str, resolver: LinkResolver) -> None:
        self._source_slug = source_slug
        self._page_url = page_url
        self._resolver = resolver
        self._title = title
        self._skipped: set[html.HtmlElement] = set()
        self._refs: set[str] = set()
        self._table: _Table | None = None
        self.has_ajax_content = False
        # Text above the first heading belongs to the intro.
        self.sections = [self._section(None, PAGE_INTRO_SLUG, None, "intro", None)]

    def walk(self, element: html.HtmlElement, list_depth: int = 0, in_dialog: bool = False) -> None:
        tag = element.tag
        if not isinstance(tag, str) or self._is_skipped(element):
            return
        if any(name.startswith("data-ajax-") for name in element.attrib):
            self.has_ajax_content = True
        # A dialog's text stays in the section around it, and its heading starts no section.
        in_dialog = in_dialog or not DIALOG_CLASSES.isdisjoint(element.get("class", "").split())
        if tag in HEADING_DEPTH and not in_dialog:
            self._heading(element, HEADING_DEPTH[tag])
            return

        if tag == "a" and element.get("href"):
            link = self._resolver.html_link(self._page_url, element.get("href"), _inline(element))
            if link is not None:
                self.sections[-1].links.append(link)

        if tag in CELL_TAGS:
            self._emit(" | " + self._cell(element, in_dialog))
            return
        section = self.sections[-1]
        table = self._open_table(element, section)
        row_mark = self._row_mark(element, section)
        is_block = tag in BLOCK_TAGS or tag in HEADING_DEPTH
        if tag == "li":
            self._emit("\n" + "  " * (list_depth - 1) + "- ")
        elif is_block:
            self._emit("\n")
        self._emit_text(element.text)
        for child in element:
            self.walk(child, list_depth + (tag in ("ul", "ol")), in_dialog)
            self._emit_text(child.tail)
        if is_block:
            self._emit("\n")
        if row_mark is not None:
            self._close_row(element, section, row_mark)
        if table is not None:
            self._close_table(table, section)

    def _open_table(self, element: html.HtmlElement, section: _Section) -> _Table | None:
        """Start recording the rows of an outermost table, in case it must be split."""
        if element.tag != "table" or self._table is not None:
            return None
        self._table = _Table(element, start=len(section.parts))
        return self._table

    def _close_table(self, table: _Table, section: _Section) -> None:
        self._table = None
        table.end = len(section.parts)
        # A heading inside the table started a new section: its rows cannot be cut cleanly.
        if self.sections[-1] is section:
            section.tables.append(table)

    def _row_mark(self, element: html.HtmlElement, section: _Section) -> _Mark | None:
        """Where a row of the recorded table starts. Rows of nested tables are cell text."""
        if element.tag != "tr" or self._table is None:
            return None
        if next(element.iterancestors("table"), None) is not self._table.element:
            return None
        return _Mark(len(section.parts), len(section.links))

    def _close_row(self, element: html.HtmlElement, section: _Section, mark: _Mark) -> None:
        table = self._table
        if table is None or self.sections[-1] is not section:
            return
        parts = range(mark.parts, len(section.parts))
        links = range(mark.links, len(section.links))
        table.rows.append(_Row(parts, links, _is_header(element, table)))

    def split_tables(self) -> None:
        """Cut each oversized table of an oversized section into row groups (ADR 0002).

        The parent keeps the text around the table, its caption and its header row. Each row
        group holds whole rows, after the header row when the table marks one.
        """
        sections = []
        for section in self.sections:
            sections.append(section)
            if len(_clean(section.parts)) > ROW_GROUP_BUDGET:
                sections.extend(self._row_groups(section))
        self.sections = sections

    def _row_groups(self, section: _Section) -> list[_Section]:
        groups: list[_Section] = []
        dropped_parts: set[int] = set()
        dropped_links: set[int] = set()
        for table in section.tables:
            if len(_clean(section.parts[table.start : table.end])) <= ROW_GROUP_BUDGET:
                continue
            header = [line for r in table.rows if r.is_header and (line := r.text(section))]
            for rows in _pack(section, [r for r in table.rows if not r.is_header], header):
                groups.append(self._row_group(section, rows, header, len(groups) + 1))
                for row in rows:
                    dropped_parts.update(row.parts)
                    dropped_links.update(row.links)
        if groups:
            section.has_children = True
            section.parts = [p for i, p in enumerate(section.parts) if i not in dropped_parts]
            section.links = [k for i, k in enumerate(section.links) if i not in dropped_links]
        return groups

    def _row_group(
        self, parent: _Section, rows: list[_Row], header: list[str], position: int
    ) -> _Section:
        lines = [r.text(parent) for r in rows]
        slug = slugify(lines[0].split(" | ")[0]) or str(position)
        if page_ref(self._source_slug, (*parent.slugs, slug)) in self._refs:
            slug = f"{slug}-{position}"
        group = self._section(parent, slug, None, ROWS_KIND, None)
        group.url = parent.url
        group.parts = ["\n".join([*header, *lines])]
        group.links = [link for r in rows for link in r.link_items(parent)]
        # Only a single row larger than the budget gets here: a row is never cut.
        if len(group.parts[0]) > ROW_GROUP_BUDGET:
            logger.warning(
                "%s: a table row is over the %d-character row group budget, kept whole",
                group.ref,
                ROW_GROUP_BUDGET,
            )
        return group

    def _cell(self, element: html.HtmlElement, in_dialog: bool) -> str:
        """A table cell on one line, so its row stays one line. Blocks inside are joined by '; '."""
        section = self.sections[-1]
        row_parts, section.parts = section.parts, []
        self._emit_text(element.text)
        for child in element:
            self.walk(child, in_dialog=in_dialog)
            self._emit_text(child.tail)
        lines = _clean(section.parts).split("\n")
        section.parts = row_parts
        return "; ".join(line.strip().removeprefix("- ") for line in lines)

    def _is_skipped(self, element: html.HtmlElement) -> bool:
        return (
            element.tag in SKIPPED_TAGS
            or element in self._skipped
            or not SKIPPED_CLASSES.isdisjoint(element.get("class", "").split())
        )

    def _heading(self, element: html.HtmlElement, depth: int) -> None:
        text = _inline(element)
        if text.lower() == TABLE_OF_CONTENTS:
            following = element.getnext()
            if following is not None and following.tag in ("ul", "ol"):
                self._skipped.add(following)
            return
        if not text:
            return
        # An h3 nests under the h2 before it. One with no h2 above it stands alone.
        parent = next((s for s in reversed(self.sections) if s.kind == KIND[0]), None)
        slug, anchor = slugify(text) or "section", element.get("id")
        if depth == 0 or parent is None:
            self.sections.append(self._section(None, slug, text, KIND[0], anchor))
        else:
            parent.has_children = True
            self.sections.append(self._section(parent, slug, text, KIND[1], anchor))

    def _section(
        self,
        parent: _Section | None,
        slug: str,
        heading: str | None,
        kind: str,
        anchor: str | None,
    ) -> _Section:
        parent_slugs = parent.slugs if parent else ()
        unique, n = slug, 1
        while page_ref(self._source_slug, (*parent_slugs, unique)) in self._refs:
            n += 1
            unique = f"{slug}-{n}"
        slugs = (*parent_slugs, unique)
        ref = page_ref(self._source_slug, slugs)
        self._refs.add(ref)
        path = parent.heading_path if parent else (self._title,)
        return _Section(
            ref=ref,
            parent_ref=parent.ref if parent else None,
            kind=kind,
            depth=len(slugs) - 1,
            slugs=slugs,
            heading_path=(*path, heading) if heading else path,
            # A heading with an id can be linked to directly; otherwise link to the page.
            url=f"{self._page_url}#{anchor}" if anchor else self._page_url,
            anchor=anchor,
        )

    def _emit(self, text: str | None) -> None:
        if text:
            self.sections[-1].parts.append(text)

    def _emit_text(self, text: str | None) -> None:
        # Line breaks in the HTML source are formatting; only block tags start a new line.
        if text:
            self._emit(re.sub(r"\s+", " ", text))


def _is_header(row: html.HtmlElement, table: _Table) -> bool:
    """A row the table marks as its header: in <thead>, or a leading row of <th> cells only."""
    if row.getparent().tag == "thead":
        return True
    if table.element.find("thead") is not None or any(not r.is_header for r in table.rows):
        return False
    cells = [cell for cell in row if cell.tag in CELL_TAGS]
    return bool(cells) and all(cell.tag == "th" for cell in cells)


def _pack(section: _Section, rows: list[_Row], header: list[str]) -> list[list[_Row]]:
    """Whole rows in order, as many to a group as fit the budget with the header above them.

    A row that does not fit even alone still gets a group of its own.
    """
    groups: list[list[_Row]] = []
    lines: list[str] = []
    for row in rows:
        line = row.text(section)
        if not line:
            continue
        if not groups or len("\n".join([*header, *lines, line])) > ROW_GROUP_BUDGET:
            groups.append([])
            lines = []
        groups[-1].append(row)
        lines.append(line)
    return groups


def _inline(element: html.HtmlElement) -> str:
    return " ".join(element.text_content().split())


def _clean(parts: list[str]) -> str:
    """One line per block, list items as indented bullets, table cells joined by ' | '."""
    lines = []
    for line in "".join(parts).split("\n"):
        indent = re.match(r" *(?=- )", line)
        text = " ".join(line.split()).removeprefix("| ")
        if text and text != "-":
            lines.append((indent.group(0) if indent else "") + text)
    return "\n".join(lines)
