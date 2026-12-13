"""A small, deterministic PDF writer for the layer B corpus (M4-06b).

``reportlab`` is not a dependency of this repository, and the M3 builder in
``knowserve_core.testing_fixtures`` writes one line per page. The corpus needs real paragraphs and
ruled tables, so this module writes them directly: Helvetica and Helvetica-Bold, ASCII text only,
word-wrapped paragraphs, tables drawn with cell borders. Output is byte-for-byte reproducible (no
timestamps, no random ids), so a test can regenerate the corpus and compare it with the committed
files.
"""

from __future__ import annotations

import hashlib
import io
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass

PAGE_WIDTH, PAGE_HEIGHT = 612, 792
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 72, 72, 72
BODY_SIZE, HEADING_SIZE, TABLE_SIZE = 10.5, 15, 9.5
LINE_HEIGHT = 14.5
WRAP_CHARS = 88
ROW_HEIGHT = 20


@dataclass(frozen=True)
class Heading:
    text: str


@dataclass(frozen=True)
class Paragraph:
    text: str


@dataclass(frozen=True)
class Table:
    """The first row is the header. Cells are short single-line strings."""

    rows: tuple[tuple[str, ...], ...]


Block = Heading | Paragraph | Table


def page_text(blocks: Sequence[Block]) -> str:
    """The authored text of a page: blocks separated by a blank line, table rows as ``a | b | c``.
    This is what the dataset's evidence quotes are checked against first, before extraction."""
    parts: list[str] = []
    for block in blocks:
        if isinstance(block, Table):
            parts.append("\n".join(" | ".join(row) for row in block.rows))
        else:
            parts.append(block.text)
    return "\n\n".join(parts)


def _escape(text: str) -> str:
    if not text.isascii():
        raise ValueError(f"the corpus is ASCII only: {text!r}")
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _text(font: str, size: float, x: float, y: float, text: str) -> str:
    return f"BT /{font} {size} Tf {x:.2f} {y:.2f} Td ({_escape(text)}) Tj ET\n"


def _page_stream(blocks: Sequence[Block]) -> bytes:
    out: list[str] = []
    y = PAGE_HEIGHT - MARGIN_TOP
    usable = PAGE_WIDTH - 2 * MARGIN_X
    for block in blocks:
        if isinstance(block, Heading):
            y -= HEADING_SIZE
            out.append(_text("F2", HEADING_SIZE, MARGIN_X, y, block.text))
            y -= 12
        elif isinstance(block, Paragraph):
            for line in textwrap.wrap(
                block.text, WRAP_CHARS, break_long_words=False, break_on_hyphens=False
            ):
                y -= LINE_HEIGHT
                out.append(_text("F1", BODY_SIZE, MARGIN_X, y, line))
            y -= 8
        else:
            columns = len(block.rows[0])
            width = usable / columns
            for r, row in enumerate(block.rows):
                if len(row) != columns:
                    raise ValueError("every table row needs the same number of cells")
                top = y
                y -= ROW_HEIGHT
                for c, cell in enumerate(row):
                    x = MARGIN_X + c * width
                    out.append(f"{x:.2f} {y:.2f} {width:.2f} {ROW_HEIGHT} re S\n")
                    font = "F2" if r == 0 else "F1"
                    out.append(_text(font, TABLE_SIZE, x + 6, top - 13.5, cell))
            y -= 10
        if y < MARGIN_BOTTOM:
            raise ValueError("a page overflows; split it")
    return "".join(out).encode("ascii")


def build_pdf(pages: Sequence[Sequence[Block]]) -> bytes:
    """A valid PDF with one page per item."""
    if not pages:
        raise ValueError("a PDF needs at least one page")
    n = len(pages)
    # Objects: 1 catalog, 2 pages, 3 regular font, 4 bold font, then (page, content) pairs from 5.
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: f"<< /Type /Pages /Kids [{' '.join(f'{5 + 2 * i} 0 R' for i in range(n))}] "
        f"/Count {n} >>".encode(),
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    }
    for i, blocks in enumerate(pages):
        page_num, content_num = 5 + 2 * i, 6 + 2 * i
        objects[page_num] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_num} 0 R >>"
        ).encode()
        data = _page_stream(blocks)
        objects[content_num] = (
            b"<< /Length " + str(len(data)).encode() + b" >>\nstream\n" + data + b"endstream"
        )
    file_id = hashlib.md5(b"knowserve-layer-b" + str(n).encode()).hexdigest()
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for num in sorted(objects):
        offsets[num] = out.tell()
        out.write(f"{num} 0 obj\n".encode() + objects[num] + b"\nendobj\n")
    size = max(objects) + 1
    xref = out.tell()
    out.write(f"xref\n0 {size}\n".encode() + b"0000000000 65535 f \n")
    for num in range(1, size):
        out.write(f"{offsets[num]:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {size} /Root 1 0 R /ID [<{file_id}> <{file_id}>] >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()
