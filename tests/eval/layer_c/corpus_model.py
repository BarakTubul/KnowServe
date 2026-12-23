"""The document model of the layer C corpus (M6-02)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from layer_b.pdf_builder import Block, Heading, Paragraph, Table

H, P, T = Heading, Paragraph, Table

HR, FIN, ENG, LEGAL, SALES = "human-resources", "finance", "engineering", "legal", "sales"
ALL = [HR, FIN, ENG, LEGAL, SALES]


@dataclass(frozen=True)
class DocSource:
    key: str
    title: str
    owner: str
    allowed: list[str]
    # The document family: related documents (versions, near-duplicates, a document and the one
    # that contradicts it) share one, and a family never crosses splits.
    family: str
    language: Literal["en", "he"]
    pages: list[list[Block]]
    revision: int = 1


def page(heading: str, *paragraphs: str) -> list[Block]:
    return [H(heading), *[P(p) for p in paragraphs]]


def table(*rows: tuple[str, ...]) -> Table:
    return T(tuple(rows))
