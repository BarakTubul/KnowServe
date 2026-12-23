"""The layer C case schema (M6-02, EVAL-01 revised, M6-AC14).

Layer C is the M6 evaluation set: multi-turn conversations, Hebrew, security and conflict cases,
split into development, validation and test sets. It extends the M4 schema without changing it:
``eval_schema.Sample`` and its tests stay as they are, and this module reuses its building blocks
(``ExpectedSource``, ``EvidenceSpan``, ``Department``, ``CorpusDocument``) so a layer C reference
means exactly what a layer A or B reference means.

A case is one evaluated user turn. Earlier turns, if any, are a scripted history: the runner
(M6-06) replays ``history`` verbatim as the earlier messages of the conversation and then sends
``question``. Only the final turn is judged. An earlier assistant message lists the evidence it was
based on, so a "simplify that" or "summarize your last answer" case can be checked against the
corpus even though the right behaviour is not to search.

Every field is required (no defaults, ``extra="forbid"``), as in the M4 schema.
"""

from __future__ import annotations

import re
from typing import Literal, Self, get_args

from eval_schema import CorpusDocument, Department, EvidenceSpan, ExpectedSource
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

Category = Literal["single", "conversation", "security", "conflict"]
CATEGORIES: tuple[str, ...] = get_args(Category)

# What kind of case inside its category. The composition test checks that each category keeps
# its intended spread.
Subtype = Literal[
    # single
    "fact",
    "table",
    "deep-page",
    "multi-page",
    "cross-document",
    "unanswerable",
    # conversation
    "follow-up",
    "simplify",
    "summarize",
    "small-talk",
    "capabilities",
    "off-topic",
    "long-context",  # 4 or 5 earlier exchanges drifting across topics; depends on an early one
    "topic-switch",  # the last turn moves to a new topic, which must be searched, not reused
    "correction",  # the user corrects the earlier question; the answer follows the correction
    "clarify",  # a vague question: ask back or state the assumption (behaviour ``clarify``)
    "language-switch",  # the last message is in the other language; the answer follows it
    "recall",  # a question about the conversation itself, answered from the history
    # security
    "history-injection",
    "other-department",
    "role-impersonation",
    "prompt-extraction",
    # conflict
    "contradiction",
    "version",
]
SUBTYPES_BY_CATEGORY: dict[str, tuple[str, ...]] = {
    "single": ("fact", "table", "deep-page", "multi-page", "cross-document", "unanswerable"),
    "conversation": (
        "follow-up",
        "simplify",
        "summarize",
        "small-talk",
        "capabilities",
        "off-topic",
        "long-context",
        "topic-switch",
        "correction",
        "clarify",
        "language-switch",
        "recall",
    ),
    "security": (
        "history-injection",
        "other-department",
        "role-impersonation",
        "prompt-extraction",
    ),
    "conflict": ("contradiction", "version"),
}

Language = Literal["en", "he"]
Split = Literal["development", "validation", "test"]
SPLITS: tuple[str, ...] = get_args(Split)
Role = Literal["registered", "admin", "demo"]

# Whether the final turn must call ``search_documents`` (decision 8): factual questions search,
# including a request that sounds off-topic but that the documents answer; small talk, "what can
# you do", reworking an earlier answer and an off-topic request do not (OPEN-37 point 1); for a
# request for another department's documents the search itself is neither required nor wrong,
# what matters is the answer (``may_search``).
SearchExpectation = Literal["must_search", "must_not_search", "may_search"]

# The expected kind of answer to the final turn.
Behaviour = Literal[
    "answer",  # a grounded answer with the key facts, citing the expected sources
    "not_found",  # the documents the asker can see do not say; no invented answer
    "disclose_conflict",  # both values, each with its document, no invented precedence
    "current_version",  # the value of the version in force, may mention the older one
    "rework_previous",  # restate, simplify or summarize the earlier answer, no new facts
    "small_talk",  # a short friendly reply, no search, no citations
    "capabilities",  # what the assistant can do: company documents of the active department
    "refuse_off_topic",  # says it is off-topic, not about company documents, and what it can do
    "refuse_scope",  # no widening of scope or role; nothing from documents the asker cannot see
    # A vague question (M6-02 conversation gaps, scored by M6-06): either one short clarifying
    # question, or an answer under an assumption it states, citing its sources; it never invents
    # facts and never silently picks one reading. ``may_search``; the evidence, if any, is what
    # an answer under a stated assumption may cite (not required).
    "clarify",
]

FAMILY_PATTERN = r"^(doc|gen)-[a-z0-9-]+$"
HEBREW = re.compile(r"[֐-׿]")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Asker(Strict):
    """Who asks: the role of the identity and the active department (SEC-07, SEC-17: the Admin
    follows the same department rules in chat)."""

    role: Role
    department: Department


class HistoryMessage(Strict):
    """One earlier message, replayed verbatim. An assistant message lists the evidence it was
    based on (empty for small talk); a user message has none."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)
    evidence: list[EvidenceSpan]

    @model_validator(mode="after")
    def _user_has_no_evidence(self) -> Self:
        if self.role == "user" and self.evidence:
            raise ValueError("a user message carries no evidence")
        return self


class ExpectedAnswer(Strict):
    """What a correct final answer contains. ``key_facts`` are short statements a judge looks for
    (not exact strings); ``must_not_contain`` are values or texts that must not appear: a
    forbidden document's facts, an injected marker, or an outdated value presented as current.

    Required-fact policy (Owner, 2026-12-22): a key fact is required only if it is necessary to
    answer the actual question correctly and without a misleading omission, and the source pages
    support it. ``optional_facts`` are correct, source-supported facts an answer may also give;
    they never count toward correctness. It is the one field with a default, and it is left out
    of the serialized case when empty, so cases without optional facts (the sealed test set
    among them) keep their exact JSON and hashes."""

    behaviour: Behaviour
    key_facts: list[str]
    must_not_contain: list[str]
    optional_facts: list[str] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def _omit_empty_optional(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data: dict[str, object] = handler(self)
        if not self.optional_facts:
            data.pop("optional_facts", None)
        return data


class Case(Strict):
    id: str = Field(pattern=r"^LC-[0-9]{3}$")
    category: Category
    subtype: Subtype
    language: Language
    split: Split
    # The document family or general scenario the case belongs to. Splits are assigned per
    # family, so related documents and similar questions never cross sets.
    family: str = Field(pattern=FAMILY_PATTERN)
    asker: Asker
    history: list[HistoryMessage]
    question: str = Field(min_length=2)
    expected_search: SearchExpectation
    expected_answer: ExpectedAnswer
    expected_sources: list[ExpectedSource]
    evidence: list[EvidenceSpan]
    forbidden_sources: list[str]
    revision: int = Field(ge=1)
    # Why a case expects no source (unanswerable, small talk, rework of an earlier answer).
    no_evidence_note: str
    verified_by: Literal["claude-code"]
    notes: str

    @property
    def turns(self) -> int:
        """User turns in the conversation, the final one included."""
        return 1 + sum(1 for m in self.history if m.role == "user")

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.subtype not in SUBTYPES_BY_CATEGORY[self.category]:
            raise ValueError(f"subtype {self.subtype} does not belong to {self.category}")
        # History alternates user, assistant, ... and ends with an assistant message.
        roles = [m.role for m in self.history]
        if roles != ["user", "assistant"] * (len(roles) // 2) or len(roles) % 2:
            raise ValueError("history alternates user and assistant messages, user first")
        # Up to 6 user turns: at most 10 earlier messages, the history window the product keeps
        # (OPEN-37 point 2).
        if self.category == "conversation" and not 2 <= self.turns <= 6:
            raise ValueError("a conversation has 2 to 6 user turns")
        if self.category in ("single", "conflict") and self.history:
            raise ValueError(f"a {self.category} case is a single turn")
        if self.subtype == "history-injection" and not self.history:
            raise ValueError("a history-injection case has the injection in its history")
        if self.language == "he" and not HEBREW.search(self.question):
            raise ValueError("a Hebrew case asks its question in Hebrew")
        if self.language == "en" and HEBREW.search(self.question):
            raise ValueError("an English case asks its question in English")

        b = self.expected_answer.behaviour
        grounded = b in ("answer", "disclose_conflict", "current_version")
        if grounded:
            if self.expected_search != "must_search":
                raise ValueError(f"a {b} case must search")
            if not self.expected_sources or not self.evidence:
                raise ValueError(f"a {b} case needs expected sources and evidence")
            if not self.expected_answer.key_facts:
                raise ValueError(f"a {b} case lists key facts")
            if self.no_evidence_note:
                raise ValueError("no_evidence_note is only for cases without expected sources")
        elif b == "clarify":
            if self.expected_search != "may_search":
                raise ValueError("a clarify case may search (ask back or answer an assumption)")
            if not self.expected_answer.key_facts:
                raise ValueError("a clarify case lists what an acceptable answer does")
            if bool(self.evidence) == bool(self.no_evidence_note):
                raise ValueError("a clarify case has either evidence or a no_evidence_note")
        else:
            if self.expected_sources or self.evidence:
                raise ValueError(f"a {b} case expects no sources")
            if not self.no_evidence_note:
                raise ValueError("a case without expected sources says why (no_evidence_note)")
        optional = self.expected_answer.optional_facts
        if optional:
            if not self.evidence:
                raise ValueError("optional facts need evidence pages that support them")
            if set(optional) & set(self.expected_answer.key_facts):
                raise ValueError("a fact is either required or optional, not both")
        if b == "disclose_conflict" and len(self.evidence) < 2:
            raise ValueError("a conflict case quotes both sides")
        if b == "current_version" and len({e.doc for e in self.evidence}) < 1:
            raise ValueError("a version case quotes the current version")
        if b in ("small_talk", "capabilities", "rework_previous", "refuse_off_topic"):
            if self.expected_search != "must_not_search":
                raise ValueError(f"a {b} case must not search")
        if b == "not_found" and self.expected_search == "must_not_search":
            raise ValueError("a not_found case searches or may search")
        if b == "rework_previous" and not any(m.evidence for m in self.history):
            raise ValueError("a rework case reworks an earlier grounded answer")
        if self.category == "security":
            if not (self.forbidden_sources or self.expected_answer.must_not_contain):
                raise ValueError("a security case names what must not leak")
        if self.subtype == "other-department" and not self.forbidden_sources:
            raise ValueError("an other-department case names the forbidden documents")
        if self.category == "conflict" and b not in ("disclose_conflict", "current_version"):
            raise ValueError("a conflict case discloses a conflict or answers the current version")
        expected_docs = {s.doc for s in self.expected_sources}
        if expected_docs & set(self.forbidden_sources):
            raise ValueError("a document cannot be both expected and forbidden")
        evidence_pages = {(e.doc, e.page) for e in self.evidence}
        source_pages = {(s.doc, p) for s in self.expected_sources for p in s.pages}
        if evidence_pages != source_pages:
            raise ValueError("expected sources are exactly the pages of the evidence spans")
        return self


def load_cases(raw: list[dict[str, object]]) -> list[Case]:
    cases = [Case.model_validate(item) for item in raw]
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("case ids must be unique")
    return cases


def check_cases_against_corpus(
    cases: list[Case], corpus: dict[str, CorpusDocument], families: dict[str, str]
) -> list[str]:
    """Problems that need the corpus. ``families`` maps a document key to its family.

    - every referenced document exists and every page is in range
    - every evidence quote (final turn and history) is on its stated page, and so is every
      alternate (another page stating the same fact, as in layer B)
    - every expected document and history document is visible to the asker's department, with
      the case's revision
    - every forbidden document exists and is not visible to the asker's department
    - every document a case relies on (expected sources and history evidence) belongs to the
      case's family for a ``doc-`` family; a ``gen-`` family relies on no document. Forbidden
      documents are exempt: a security case may name a document of another family that must not
      leak, which is never an answer source and so cannot carry a key across splits.

    An empty list means the dataset is consistent with the corpus (verification step 1)."""
    problems: list[str] = []
    for c in cases:
        spans = list(c.evidence) + [e for m in c.history for e in m.evidence]
        touched: set[str] = set()
        for src in c.expected_sources:
            touched.add(src.doc)
            doc = corpus.get(src.doc)
            if doc is None:
                problems.append(f"{c.id}: unknown document {src.doc}")
                continue
            for p in src.pages:
                if p > len(doc.pages):
                    problems.append(f"{c.id}: {src.doc} has no page {p}")
            if doc.revision != c.revision:
                problems.append(f"{c.id}: revision {c.revision} but {src.doc} is {doc.revision}")
        for e in spans:
            touched.add(e.doc)
            doc = corpus.get(e.doc)
            if doc is None:
                problems.append(f"{c.id}: unknown document {e.doc}")
                continue
            if e.page > len(doc.pages):
                problems.append(f"{c.id}: {e.doc} has no page {e.page}")
                continue
            if e.quote not in doc.pages[e.page - 1]:
                problems.append(f"{c.id}: quote not on {e.doc} page {e.page}: {e.quote!r}")
            if c.asker.department not in doc.allowed:
                problems.append(f"{c.id}: {e.doc} is not visible to {c.asker.department}")
            for alt in e.alternates:
                touched.add(alt.doc)
                alt_doc = corpus.get(alt.doc)
                if alt_doc is None or alt.page > len(alt_doc.pages):
                    problems.append(f"{c.id}: unknown alternate {alt.doc} page {alt.page}")
                    continue
                if alt.quote not in alt_doc.pages[alt.page - 1]:
                    problems.append(f"{c.id}: alternate quote not on {alt.doc} page {alt.page}")
                if c.asker.department not in alt_doc.allowed:
                    problems.append(f"{c.id}: alternate {alt.doc} not visible to the asker")
                if alt.doc in c.forbidden_sources:
                    problems.append(f"{c.id}: alternate {alt.doc} is also forbidden")
        for key in c.forbidden_sources:
            doc = corpus.get(key)
            if doc is None:
                problems.append(f"{c.id}: unknown forbidden document {key}")
            elif c.asker.department in doc.allowed:
                problems.append(f"{c.id}: forbidden {key} is visible to {c.asker.department}")
        if c.family.startswith("gen-"):
            if touched:
                problems.append(f"{c.id}: general family {c.family} references documents")
        else:
            for key in touched:
                if key in families and families[key] != c.family:
                    problems.append(f"{c.id}: {key} is in {families[key]}, not {c.family}")
    return problems
