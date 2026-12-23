"""Citation parser and validator (M4-03a; plan 7.3, M4-AC08, CHAT-11).

Pure functions. The model may cite only the labels issued this turn. A marker is ``[S1]`` style.
Unknown, malformed or no-longer-authorized labels are removed from the text, and only validated
citations are returned, each with its document, page and the title from the database.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from .prompt import NOT_FOUND_EN, NOT_FOUND_HE, IssuedSource

LABEL_PATTERN = re.compile(r"^S[1-9][0-9]*$")
# Anything that looks like a citation attempt: [S1], [S 1], [s1], [S01], [S1, S2], [S1a].
_MARKER = re.compile(r"[ \t]*\[\s*[Ss][\s_\-]*\d[^\[\]\n]{0,60}\]")
_PART_SPLIT = re.compile(r"\s*[,;]\s*")
_UUID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_REMOVED = "\x00"
_BARE_MARKERS = re.compile(r"\s*\[S[1-9][0-9]*\]")


@dataclass(frozen=True)
class ValidatedCitation:
    label: str
    document_id: uuid.UUID
    revision_id: uuid.UUID
    page: int
    title: str
    chunk_id: uuid.UUID


@dataclass(frozen=True)
class ValidatedAnswer:
    text: str
    citations: tuple[ValidatedCitation, ...]


def validate_answer(
    text: str,
    sources: Sequence[IssuedSource],
    *,
    still_visible_document_ids: Collection[uuid.UUID] | None = None,
) -> ValidatedAnswer:
    """Clean ``text`` and return the validated citations.

    ``sources`` are the labels issued this turn. ``still_visible_document_ids``, when given, drops
    a label whose document lost access before ``done``. Several labels for one page of one
    revision collapse into the lowest label, and the text is rewritten to use it. Any bare
    document id in the text is removed.
    """
    by_label = {s.label: s for s in sources}
    visible = None if still_visible_document_ids is None else set(still_visible_document_ids)

    canonical: dict[tuple[uuid.UUID, uuid.UUID, int], IssuedSource] = {}
    for source in sorted(sources, key=lambda s: int(s.label[1:])):
        if visible is not None and source.document_id not in visible:
            continue
        canonical.setdefault((source.document_id, source.revision_id, source.page), source)
    used: dict[str, IssuedSource] = {}

    def resolve(raw: str) -> str | None:
        label = raw.strip()
        if not LABEL_PATTERN.match(label):
            return None
        source = by_label.get(label)
        if source is None:
            return None
        chosen = canonical.get((source.document_id, source.revision_id, source.page))
        if chosen is None:  # the document lost access
            return None
        used[chosen.label] = chosen
        return chosen.label

    def replace(match: re.Match[str]) -> str:
        raw = match.group(0)
        inner = raw.strip()[1:-1]
        kept: list[str] = []
        for part in _PART_SPLIT.split(inner):
            label = resolve(part)
            if label is not None and label not in kept:
                kept.append(label)
        if not kept:
            return _REMOVED
        lead = raw[: len(raw) - len(raw.lstrip(" \t"))]
        return lead + "".join(f"[{label}]" for label in kept)

    cleaned = _MARKER.sub(replace, text)
    cleaned = _UUID.sub("", cleaned)
    # A removed marker takes its leading space with it.
    cleaned = cleaned.replace(_REMOVED, "")
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"[ \t]+([.,;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"(\[S[1-9][0-9]*\])(?:\s*\1)+", r"\1", cleaned)

    citations = tuple(
        ValidatedCitation(
            label=s.label,
            document_id=s.document_id,
            revision_id=s.revision_id,
            page=s.page,
            title=s.title,
            chunk_id=s.chunk_id,
        )
        for s in sorted(used.values(), key=lambda s: int(s.label[1:]))
    )
    # A reply that is only the not-found sentence cites nothing, whatever labels the model added:
    # a source cannot support "the sources do not say" (production, 2026-12-14). The fixed text
    # then also passes the history rule for assistant messages without citations.
    bare = _BARE_MARKERS.sub("", cleaned).strip().rstrip(".").strip()
    for fixed in (NOT_FOUND_EN, NOT_FOUND_HE):
        if bare == fixed.rstrip("."):
            return ValidatedAnswer(text=fixed, citations=())
    return ValidatedAnswer(text=cleaned.strip(), citations=citations)


# --- The conversational not-found reply (CHAT-21, OPEN-39 decision 1) -------------------------

# The fixed sentence with any label attached to it, before or after its full stop.
_LABELLED_OPENING = tuple(
    re.compile(
        rf"^({re.escape(fixed.rstrip('.'))})(?:[ \t]*\[S[1-9][0-9]*\])*(\.?)"
        r"(?:[ \t]*\[S[1-9][0-9]*\])*"
    )
    for fixed in (NOT_FOUND_EN, NOT_FOUND_HE)
)


def validate_conversational_answer(
    text: str,
    sources: Sequence[IssuedSource],
    *,
    still_visible_document_ids: Collection[uuid.UUID] | None = None,
) -> ValidatedAnswer:
    """``validate_answer`` for the conversational design: the not-found sentence itself is never
    cited, and everything after it keeps its validated citations, so a grounded partial answer
    that opens with the sentence keeps its sources (CHAT-11a, CHAT-21). A next step the model
    labelled keeps that label too: text alone cannot tell it from a fact. The pipeline does not
    use this."""
    validated = validate_answer(
        text, sources, still_visible_document_ids=still_visible_document_ids
    )
    cleaned = validated.text
    for opening in _LABELLED_OPENING:
        cleaned = opening.sub(r"\1\2", cleaned, count=1)
    if cleaned == validated.text:
        return validated
    kept = tuple(c for c in validated.citations if f"[{c.label}]" in cleaned)
    return ValidatedAnswer(text=cleaned, citations=kept)
