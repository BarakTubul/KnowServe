"""Right-to-left PDF pages are extracted in logical order (OPEN-37 point 5, M6).

PyMuPDF4LLM reverses the word order of Hebrew pages and glues numbers to words; the extractor
now takes PyMuPDF's plain text for pages that are mostly Hebrew or Arabic letters and keeps
PyMuPDF4LLM for every other page.
"""

from __future__ import annotations

import re

import pymupdf

from knowserve_core._pdf_extract_child import _is_rtl
from knowserve_core.pdf_extraction import extract_pdf

HE_SENTENCE = "מדיניות הנסיעות חלה על כל העובדים במשרד בתל אביב"
EN_HEADING = "Travel policy for the London office"


def _pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for html in pages:
        page = doc.new_page(width=612, height=792)
        page.insert_htmlbox(pymupdf.Rect(72, 72, 540, 720), html)
    data = doc.tobytes()
    doc.close()
    return data


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def test_is_rtl_by_share_of_letters() -> None:
    assert _is_rtl(HE_SENTENCE)
    assert _is_rtl(HE_SENTENCE + " NorthTrip 2025")
    assert not _is_rtl("An English page with one word: " + "שלום")
    assert not _is_rtl("1234 ----")


def test_a_hebrew_page_keeps_its_reading_order_and_an_english_page_is_unchanged() -> None:
    data = _pdf(
        [
            f'<div dir="rtl"><p>{HE_SENTENCE}.</p></div>',
            f"<h2>{EN_HEADING}</h2><p>Economy class for flights under six hours.</p>",
        ]
    )
    result = extract_pdf(data, timeout_seconds=60, max_pages=10)
    assert result.page_count == 2
    hebrew, english = (_norm(p.text) for p in result.pages)
    assert HE_SENTENCE in hebrew
    assert "#" not in hebrew  # plain text, not Markdown
    assert EN_HEADING in english
