"""The evaluation dataset schema (M4-06a, EVAL-01, M4-AC22).

Layer A and layer B (M4-06b) share it. A sample that lacks any required field is rejected, not
defaulted: ``extra="forbid"`` and no defaults on the fields EVAL-01 names (id, question, department,
expected sources and pages, revision, case type, ``verified_by``, evidence span).

Documents are named by a stable key (``fin-travel``), never by a database id, so the references stay
valid across re-chunking and across databases (EVAL-02). The corpus maps a key to its pages.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

CaseType = Literal[
    "answerable",
    "unanswerable",
    "conflicting",
    "cross-document",
    "multi-page",
    "injection",
    "permission",
]
CASE_TYPES: tuple[str, ...] = get_args(CaseType)

VerifiedBy = Literal["claude-code", "independent-reviewer", "owner"]

# The slices a case waits for (docs/milestones/M4/plan.md section 9). M4-03a: prompt builder,
# citation parser and validator, history filter. M4-03c: the stream endpoint.
Dependency = Literal["M4-03a", "M4-03c"]

Department = Literal["human-resources", "finance", "engineering", "legal", "sales"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExpectedSource(Strict):
    """A document (by key) and the 1-based pages that hold the answer."""

    doc: str = Field(min_length=1)
    pages: list[int] = Field(min_length=1)

    @model_validator(mode="after")
    def _pages_positive(self) -> Self:
        if any(p < 1 for p in self.pages):
            raise ValueError("pages are 1-based")
        return self


class AlternateEvidence(Strict):
    """Another page that states the same fact as the span it belongs to (layer B). Retrieving it
    is as good as retrieving the span's own page, so the label must not penalize it."""

    doc: str = Field(min_length=1)
    page: int = Field(ge=1)
    quote: str = Field(min_length=3)


class EvidenceSpan(Strict):
    """A quoted span that must appear on the stated page of the stated document."""

    doc: str = Field(min_length=1)
    page: int = Field(ge=1)
    quote: str = Field(min_length=3)
    # Valid alternative sources for this same fact. Empty for every layer A sample.
    alternates: list[AlternateEvidence] = Field(default_factory=list)


class Sample(Strict):
    id: str = Field(pattern=r"^[A-Z]+-[0-9]{2,3}$")
    question: str = Field(min_length=3)
    department: Department
    expected_sources: list[ExpectedSource]
    forbidden_sources: list[str]
    revision: int = Field(ge=1)
    case_type: CaseType
    verified_by: VerifiedBy
    evidence: list[EvidenceSpan]
    # Why an unanswerable question has no evidence. Empty for every other case type.
    no_evidence_note: str
    # Empty: the case runs now against the real retriever. Otherwise it is pending on those slices.
    depends_on: list[Dependency]
    # A named variation the runner understands (for example ``revoke_access_then_ask``).
    scenario: str | None
    notes: str

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        # Only these case types may have nothing to retrieve: the right outcome is "no chunks".
        may_be_empty = self.case_type in ("unanswerable", "injection", "permission")
        if self.case_type == "unanswerable" and self.expected_sources:
            raise ValueError("an unanswerable sample has no expected sources")
        if self.expected_sources:
            if not self.evidence:
                raise ValueError("a sample with expected sources needs an evidence span")
            if self.no_evidence_note:
                raise ValueError("no_evidence_note is only for samples without expected sources")
        else:
            if not may_be_empty:
                raise ValueError(f"a {self.case_type} sample needs expected sources")
            if self.evidence:
                raise ValueError("a sample without expected sources has no evidence span")
            if not self.no_evidence_note:
                raise ValueError("a sample without expected sources says why (no_evidence_note)")
        if self.case_type in ("permission",) and not self.forbidden_sources:
            raise ValueError("a permission sample names the forbidden documents")
        expected_docs = {s.doc for s in self.expected_sources}
        if expected_docs & set(self.forbidden_sources):
            raise ValueError("a document cannot be both expected and forbidden")
        return self


class CorpusDocument(Strict):
    """A planted-fact document: one entry in ``pages`` per page."""

    key: str = Field(min_length=1)
    title: str
    owner: Department
    allowed: list[Department] = Field(min_length=1)
    pages: list[str] = Field(min_length=1)
    revision: int = Field(ge=1)


def load_samples(raw: list[dict[str, object]]) -> list[Sample]:
    samples = [Sample.model_validate(item) for item in raw]
    ids = [s.id for s in samples]
    if len(ids) != len(set(ids)):
        raise ValueError("sample ids must be unique")
    return samples


def check_against_corpus(samples: list[Sample], corpus: dict[str, CorpusDocument]) -> list[str]:
    """Problems that need the corpus: unknown documents, pages out of range, an evidence quote that
    is not on the stated page, a revision that differs, expected sources the department cannot see
    (a permission sample may expect only visible documents), and forbidden documents it can see.

    An empty list means the dataset is consistent with the corpus (M4-06a verification step 1)."""
    problems: list[str] = []
    for s in samples:
        refs = [(src.doc, p) for src in s.expected_sources for p in src.pages]
        refs += [(e.doc, e.page) for e in s.evidence]
        refs += [(a.doc, a.page) for e in s.evidence for a in e.alternates]
        for doc_key, page in refs:
            doc = corpus.get(doc_key)
            if doc is None:
                problems.append(f"{s.id}: unknown document {doc_key}")
            elif page > len(doc.pages):
                problems.append(f"{s.id}: {doc_key} has no page {page}")
        for src in s.expected_sources:
            doc = corpus.get(src.doc)
            if doc is not None:
                if s.department not in doc.allowed:
                    problems.append(f"{s.id}: expects {src.doc}, not visible to {s.department}")
                if doc.revision != s.revision:
                    problems.append(
                        f"{s.id}: revision {s.revision} but {src.doc} is {doc.revision}"
                    )
        for e in s.evidence:
            doc = corpus.get(e.doc)
            if (
                doc is not None
                and e.page <= len(doc.pages)
                and e.quote not in doc.pages[e.page - 1]
            ):
                problems.append(f"{s.id}: evidence quote not on {e.doc} page {e.page}")
            for alt in e.alternates:
                alt_doc = corpus.get(alt.doc)
                if alt_doc is None or alt.page > len(alt_doc.pages):
                    continue  # reported above as an unknown document or page
                if alt.quote not in alt_doc.pages[alt.page - 1]:
                    problems.append(f"{s.id}: alternate quote not on {alt.doc} page {alt.page}")
                if s.department not in alt_doc.allowed:
                    problems.append(f"{s.id}: alternate {alt.doc} not visible to {s.department}")
                if alt.doc in s.forbidden_sources:
                    problems.append(f"{s.id}: alternate {alt.doc} is also forbidden")
        for key in s.forbidden_sources:
            doc = corpus.get(key)
            if doc is None:
                problems.append(f"{s.id}: unknown forbidden document {key}")
            elif s.department in doc.allowed and not (s.scenario or "").startswith("revoke"):
                # A revocation scenario starts with the document visible and removes the access.
                problems.append(f"{s.id}: forbidden {key} is visible to {s.department}")
    return problems


def stable_hash(payload: object) -> str:
    """SHA-256 of canonical JSON, for the dataset and corpus hashes of the report (EVAL-08)."""
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode()).hexdigest()
