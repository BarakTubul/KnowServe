"""The layer C corpus (M6-02): 28 fictional Northwind Logistics documents in 13 families.

The same made-up company and the same five departments as the M4 corpus (``layer_b``), with new
documents: long ones where the answer sits deep inside, tables, policies in two versions (2024 or
2022 against 2025, where the newer one says it replaces the older), pairs that contradict each
other without saying which applies, and Hebrew documents for the Tel Aviv office.

``FAMILIES`` groups related documents. Splits are assigned per family (``splits.py``), so a
policy and its other version, or a document and the one that contradicts it, never sit in
different sets.
"""

from __future__ import annotations

from layer_c.corpus_en import SHORT_DOCS
from layer_c.corpus_he import HEBREW_DOCS
from layer_c.corpus_long import LONG_DOCS
from layer_c.corpus_model import DocSource

DOCS: list[DocSource] = sorted([*SHORT_DOCS, *LONG_DOCS, *HEBREW_DOCS], key=lambda d: d.key)

FAMILIES: dict[str, str] = {d.key: d.family for d in DOCS}

# What each documented conflict is, for the review packs and the notes of conflict cases.
CONTRADICTIONS: dict[str, tuple[str, str, str]] = {
    "travel-claims": (
        "fin-travel-policy-2025",
        "fin-travel-faq-he",
        "expense claim deadline: 45 days in the policy, 30 days in the Hebrew FAQ",
    ),
    "procurement-quotes": (
        "fin-procurement-manual",
        "fin-vendor-onboarding-checklist",
        "three quotes: above 10,000 EUR in the manual, above 15,000 EUR in the checklist",
    ),
    "benefits-learning": (
        "hr-benefits-guide-2025",
        "hr-benefits-summary-he",
        "learning budget: 1,200 EUR in the guide, 1,000 EUR in the Hebrew summary",
    ),
    "security-passwords": (
        "eng-security-handbook",
        "eng-password-standard-2023",
        "password length 14 against 12, no scheduled change against every 90 days",
    ),
    "release-freeze": (
        "eng-release-process",
        "eng-change-freeze-calendar-2025",
        "year-end freeze: 20 December to 2 January against 15 December 2025 to 5 January 2026",
    ),
    "sales-discount": (
        "sales-playbook",
        "sales-pricing-sheet-he",
        "sales manager discount approval: up to 20% in the playbook, up to 15% in the Hebrew sheet",
    ),
    # Found by the independent review (systemic issue 5). No answer key depends on it: the
    # cases that touch booking (LC-012, LC-022, LC-025) use only "book through NorthTrip".
    "travel-direct-booking": (
        "fin-travel-policy-2025",
        "fin-travel-faq-he",
        "booking directly with airlines: reimbursed when NorthTrip had no availability in the "
        "2025 policy, never allowed in the Hebrew FAQ",
    ),
}

# Older version -> the version that says it replaces it.
VERSIONS: dict[str, str] = {
    "fin-travel-policy-2024": "fin-travel-policy-2025",
    "hr-leave-policy-2024": "hr-leave-policy-2025",
    "legal-retention-schedule-2022": "legal-data-retention-policy-2025",
    "sales-commission-plan-2024": "sales-commission-plan-2025",
}
