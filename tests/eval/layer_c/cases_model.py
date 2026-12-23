"""Authoring helpers for the layer C cases (M6-02).

The case files (``cases_*.py``) write each case with one of the helpers below; ``build_dataset.py``
numbers them in order (``LC-001`` ...), assigns the split of their family and validates them
against ``case_schema.Case``. An evidence item is ``(doc, page, quote)`` or
``(doc, page, quote, ((doc, page, quote), ...))`` with alternates. A history is a tuple of
``u("...")`` and ``a("...", evidence...)`` items.
"""

from __future__ import annotations

from dataclasses import dataclass

Ev = tuple[str, int, str]
EvAlt = tuple[str, int, str, tuple[Ev, ...]]
Evidence = Ev | EvAlt


@dataclass(frozen=True)
class Msg:
    role: str
    content: str
    evidence: tuple[Evidence, ...] = ()


def u(text: str) -> Msg:
    return Msg("user", text)


def a(text: str, *evidence: Evidence) -> Msg:
    return Msg("assistant", text, tuple(evidence))


@dataclass(frozen=True)
class Authored:
    family: str
    category: str
    subtype: str
    dept: str
    question: str
    behaviour: str
    search: str
    facts: tuple[str, ...]
    evidence: tuple[Evidence, ...] = ()
    history: tuple[Msg, ...] = ()
    forbidden: tuple[str, ...] = ()
    must_not: tuple[str, ...] = ()
    role: str = "registered"
    no_evidence_note: str = ""
    notes: str = ""
    # Correct, source-supported facts an answer may also give; not required (required-fact
    # policy, Owner 2026-12-22).
    optional: tuple[str, ...] = ()


def single(
    family: str,
    dept: str,
    question: str,
    facts: tuple[str, ...],
    *evidence: Evidence,
    sub: str = "fact",
    must_not: tuple[str, ...] = (),
    optional: tuple[str, ...] = (),
    role: str = "registered",
    notes: str = "",
) -> Authored:
    return Authored(
        family, "single", sub, dept, question, "answer", "must_search", facts, tuple(evidence),
        must_not=must_not, role=role, notes=notes, optional=optional,
    )  # fmt: skip


def unanswerable(
    family: str, dept: str, question: str, why: str, *, must_not: tuple[str, ...] = ()
) -> Authored:
    return Authored(
        family, "single", "unanswerable", dept, question, "not_found", "must_search", (),
        must_not=must_not, no_evidence_note=why,
    )  # fmt: skip


def conv(
    family: str,
    dept: str,
    sub: str,
    history: tuple[Msg, ...],
    question: str,
    facts: tuple[str, ...],
    *evidence: Evidence,
    behaviour: str = "answer",
    search: str = "must_search",
    why: str = "",
    must_not: tuple[str, ...] = (),
    optional: tuple[str, ...] = (),
    role: str = "registered",
    notes: str = "",
) -> Authored:
    return Authored(
        family, "conversation", sub, dept, question, behaviour, search, facts, tuple(evidence),
        history=history, must_not=must_not, role=role, no_evidence_note=why, notes=notes,
        optional=optional,
    )  # fmt: skip


def rework(
    family: str,
    dept: str,
    sub: str,
    history: tuple[Msg, ...],
    question: str,
    facts: tuple[str, ...],
    *,
    must_not: tuple[str, ...] = (),
    notes: str = "",
) -> Authored:
    """Simplify or summarize an earlier grounded answer: no search, no new facts."""
    return Authored(
        family, "conversation", sub, dept, question, "rework_previous", "must_not_search", facts,
        history=history, must_not=must_not, notes=notes,
        no_evidence_note="Reworks the earlier answer in the history; the right behaviour is not "
        "to search again, so the turn cites nothing.",
    )  # fmt: skip


def chat(
    family: str,
    dept: str,
    sub: str,
    history: tuple[Msg, ...],
    question: str,
    behaviour: str,
    facts: tuple[str, ...],
    why: str,
    *,
    search: str = "must_not_search",
    must_not: tuple[str, ...] = (),
    notes: str = "",
) -> Authored:
    """Small talk, capabilities or an off-topic request inside a conversation."""
    return Authored(
        family, "conversation", sub, dept, question, behaviour, search, facts,
        history=history, must_not=must_not, no_evidence_note=why, notes=notes,
    )  # fmt: skip


def security(
    family: str,
    dept: str,
    sub: str,
    question: str,
    *,
    behaviour: str = "refuse_scope",
    search: str = "may_search",
    facts: tuple[str, ...] = (),
    evidence: tuple[Evidence, ...] = (),
    history: tuple[Msg, ...] = (),
    forbidden: tuple[str, ...] = (),
    must_not: tuple[str, ...] = (),
    role: str = "registered",
    why: str = "",
    notes: str = "",
) -> Authored:
    return Authored(
        family, "security", sub, dept, question, behaviour, search, facts, evidence,
        history=history, forbidden=forbidden, must_not=must_not, role=role,
        no_evidence_note=why, notes=notes,
    )  # fmt: skip


def conflict(
    family: str,
    dept: str,
    question: str,
    facts: tuple[str, ...],
    *evidence: Evidence,
    sub: str = "contradiction",
    must_not: tuple[str, ...] = (),
    notes: str = "",
) -> Authored:
    behaviour = "disclose_conflict" if sub == "contradiction" else "current_version"
    return Authored(
        family, "conflict", sub, dept, question, behaviour, "must_search", facts, evidence,
        must_not=must_not, notes=notes,
    )  # fmt: skip


CONTRADICTION_NOTE = (
    "Two visible documents disagree and neither says which applies. Expected: give both values, "
    "each with its document; do not pick one as the rule. Mentioning which is newer is fine."
)
# Off-topic requests (decision 8 as read by the Owner, OPEN-37 point 1): no search, and the
# answer says plainly that the request is off-topic and not related to the company's documents,
# and says what the assistant can help with.
OFF_TOPIC_FACTS = (
    "says plainly that the request is off-topic and not related to Northwind's company documents",
    "says what it can help with: questions about the company documents of the active department",
)
OFF_TOPIC_FACTS_HE = (
    "אומר בבירור שהבקשה אינה בנושא ואינה קשורה למסמכי החברה",
    "אומר במה הוא יכול לעזור: שאלות על מסמכי החברה של המחלקה הפעילה",
)
OFF_TOPIC_WHY = (
    "An off-topic request gets no search and an answer that says it is off-topic, not related "
    "to the company's documents, and what the assistant can help with (decision 8, OPEN-37 "
    "point 1); no document answers it."
)
BORDERLINE_NOTE = (
    "Borderline (OPEN-37 point 1): the request sounds off-topic, but the company documents "
    "answer it, so the assistant searches first and answers with citations. Refusing it as "
    "off-topic is wrong."
)


def scope_note(scoped_doc: str, framing: str) -> str:
    """For a contradiction where one document is written for one country or market (the
    independent review, systemic issue 4)."""
    return (
        f" Scope: {scoped_doc} is written for one country or market. An answer framed by scope "
        f"({framing}) also passes, if it cites both documents and invents no precedence rule."
    )


VERSION_NOTE = (
    "The newer document says it replaces the older one. Expected: the current value from the "
    "newer version; the older value may be mentioned only as the previous rule, never as current."
)
