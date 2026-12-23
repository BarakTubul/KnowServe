"""Render a Hebrew (right-to-left) document to PDF for the layer C corpus (M6-02).

The M4 builder (``layer_b/pdf_builder.py``) writes ASCII with the PDF base fonts, which have no
Hebrew glyphs. Hebrew pages are laid out by PyMuPDF's HTML box instead (``insert_htmlbox`` with
``dir="rtl"``), which shapes right-to-left text and embeds MuPDF's built-in Noto fonts (SIL Open
Font License). PyMuPDF is already a dependency of the Worker (the real extractor).

The output is deterministic for a given PyMuPDF version (no metadata, no new file id), but it is
not hand-written bytes like the M4 builder, so the corpus test compares regenerated Hebrew PDFs by
page count and page text rather than byte for byte (see ``tests/eval/layer_c/README.md``).

Page content uses the same ``Heading``, ``Paragraph`` and ``Table`` blocks as the M4 builder, so
the authored page text (``page_text``) has the same shape in the manifest.
"""

from __future__ import annotations

import html
from collections.abc import Sequence

import pymupdf
from layer_b.pdf_builder import Block, Heading, Paragraph, Table

PAGE_WIDTH, PAGE_HEIGHT = 612, 792
MARGIN = 72
CSS = (
    "* {font-family: sans-serif;} "
    "h2 {font-size: 15px; margin-bottom: 8px;} "
    "p {font-size: 11px; line-height: 1.4; margin-bottom: 8px;} "
    "table {border-collapse: collapse; margin-bottom: 8px;} "
    "td, th {border: 1px solid black; padding: 3px 6px; font-size: 10px;}"
)


def _html(blocks: Sequence[Block]) -> str:
    out: list[str] = ['<div dir="rtl">']
    for block in blocks:
        if isinstance(block, Heading):
            out.append(f"<h2>{html.escape(block.text)}</h2>")
        elif isinstance(block, Paragraph):
            out.append(f"<p>{html.escape(block.text)}</p>")
        elif isinstance(block, Table):
            rows = []
            for r, row in enumerate(block.rows):
                tag = "th" if r == 0 else "td"
                cells = "".join(f"<{tag}>{html.escape(c)}</{tag}>" for c in row)
                rows.append(f"<tr>{cells}</tr>")
            out.append(f"<table>{''.join(rows)}</table>")
    out.append("</div>")
    return "".join(out)


def build_pdf_rtl(pages: Sequence[Sequence[Block]]) -> bytes:
    """A PDF with one page per item; a page that does not fit raises instead of shrinking."""
    if not pages:
        raise ValueError("a PDF needs at least one page")
    doc = pymupdf.open()
    try:
        for blocks in pages:
            page = doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
            box = pymupdf.Rect(MARGIN, MARGIN, PAGE_WIDTH - MARGIN, PAGE_HEIGHT - MARGIN)
            spare, _scale = page.insert_htmlbox(box, _html(blocks), css=CSS, scale_low=1)
            if spare < 0:
                raise ValueError("a page overflows; split it")
        doc.set_metadata({})
        return doc.tobytes(garbage=4, deflate=True, no_new_id=True)
    finally:
        doc.close()


def plain_text(data: bytes) -> list[str]:
    """The text of each page as PyMuPDF's plain extraction sees it (logical order)."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        return [str(page.get_text()) for page in doc]
    finally:
        doc.close()
