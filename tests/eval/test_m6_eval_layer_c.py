"""M6-02 (M6-AC14, M6-AC19, EVAL-01, EVAL-05, EVAL-06, EVAL-08): the public subset of the layer C
evaluation set (development and validation). Deterministic, no database, no network, no model:
these run on every PR.

They check the schema of every public case, that no document family crosses splits, that every
referenced document, page and quote exists (in the authored text and in the PDF) and that the
recorded hashes match. The held-out test cases, and the checks over the whole set, are local only
(``layer_c/heldout``, gitignored; README).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from typing import Any

import pytest
from eval_schema import stable_hash
from layer_c import build_corpus, build_dataset, checks, splits
from layer_c.case_schema import (
    CATEGORIES,
    HEBREW,
    SUBTYPES_BY_CATEGORY,
    Case,
    check_cases_against_corpus,
    load_cases,
)
from layer_c.corpus_source import CONTRADICTIONS, DOCS, FAMILIES, VERSIONS
from layer_c.pdf_hebrew import plain_text

from knowserve_core.pdf_extraction import ExtractedPage, extract_pdf

pytestmark = [pytest.mark.m6, pytest.mark.eval]

# Decision 4 started at 60/20/10/10; the Owner-approved conversation cases (M6-02 gap fill)
# moved it to about 55/25/10/10.
TARGET_SHARE = {"single": 0.55, "conversation": 0.25, "security": 0.10, "conflict": 0.10}
SHARE_TOLERANCE = 0.03
HEBREW_SHARE = (0.17, 0.25)
# The test set is sealed until M7 (README): its families, and so its cases, never change.
HELDOUT_V5_SHA256 = "93761fa1a100c863ca28cb5fb904f46f87bdf3fd6ad9d11e07567d76f34e8a1e"
# The public cases before LC-276 that layer-c-v5 corrected, and the hash of all the others.
V5_CORRECTED = {"LC-009", "LC-039", "LC-072", "LC-074", "LC-100", "LC-126", "LC-254"}
PUBLIC_V3_UNCHANGED_SHA256 = "840e7d5ce8a9b09b36de8b45958441d382708057dc4da247bebca2ffdf758366"
SEALED_TEST_FAMILIES = {
    "doc-commission",
    "doc-retention",
    "doc-security",
    "doc-workplace",
    "gen-capabilities",
}

# Terms an unanswerable question is about: none may appear anywhere in the corpus.
ABSENT_TERMS: dict[str, tuple[str, ...]] = {
    "Does the company pay for my partner": ("spouse", "accompany", "travel companion"),
    "What is the daily allowance for laundry": ("laundry",),
    "maximum hourly rate we may pay an external consultant": ("hourly",),
    "What is the 2025 budget of the Marketing department": ("marketing",),
    "Do we get a company car": ("company car",),
    "paid leave do I get for my wedding": ("wedding", "marriage"),
    "paid for on-call weeks": ("on-call pay", "on-call allowance", "standby"),
    "What is our win rate target": ("win rate",),
}


def _public() -> list[dict[str, Any]]:
    return json.loads(build_dataset.DATASET_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def cases() -> list[Case]:
    """The public subset only, also where the held-out files exist."""
    return load_cases(_public())


def test_m6_eval01_the_public_dataset_holds_no_held_out_case(cases: list[Case]) -> None:
    assert {c.split for c in cases} == {"development", "validation"}
    assert len(cases) == 206  # 198 of layer-c-v3 and 8 Level 2 cases
    assert {c.family for c in cases}.isdisjoint(SEALED_TEST_FAMILIES)


@pytest.fixture(scope="module")
def manifest_docs() -> dict[str, dict[str, object]]:
    return {str(d["key"]): d for d in build_corpus.manifest_documents()}


def _norm(text: str) -> str:
    # The base-font apostrophe comes back from extraction as a right single quote.
    return re.sub(r"\s+", " ", text.replace("*", "").replace("\u2019", "'")).strip()


def _cells(text: str) -> str:
    """Table text with cell borders as spaces: the authored ``a | b`` and the extracted
    markdown ``|a|b|`` (wrapped cells carry ``<br>``) compare equal."""
    return _norm(text.replace("<br>", " ").replace("|", " "))


def _tokens(text: str) -> Counter[str]:
    """Hebrew words and numbers, order-free: right-to-left extraction reorders words and glues
    numbers to their neighbours, so a Hebrew quote is checked token by token."""
    return Counter(re.findall(r"[֐-׿]+|\d+(?:[.,]\d+)*", text))


# --- schema and corpus ------------------------------------------------------------------------


def test_m6_eval01_every_case_matches_the_schema(cases: list[Case]) -> None:
    ids = [c.id for c in cases]
    assert ids == sorted(set(ids))
    assert {c.verified_by for c in cases} == {"claude-code"}
    for c in cases:
        assert c.language == ("he" if HEBREW.search(c.question) else "en"), c.id


def test_m6_eval01_every_reference_exists_and_every_quote_is_on_its_page(
    cases: list[Case],
) -> None:
    assert check_cases_against_corpus(cases, build_corpus.corpus_documents(), FAMILIES) == []


def test_m6_eval01_corpus_shape() -> None:
    docs = build_corpus.corpus_documents()
    entries = {str(d["key"]): d for d in build_corpus.manifest_documents()}
    assert 25 <= len(docs) <= 30
    long_docs = [d for d in docs.values() if 10 <= len(d.pages) <= 30]
    assert len(long_docs) >= 3
    assert max(len(d.pages) for d in docs.values()) <= 30
    assert sum(1 for e in entries.values() if e["language"] == "he") >= 4
    assert any(" | " in page for d in docs.values() for page in d.pages)  # tables
    for d in docs.values():
        assert d.allowed and d.owner in d.allowed, d.key  # explicit department access
    departments = {dep for d in docs.values() for dep in d.allowed}
    assert departments == {"human-resources", "finance", "engineering", "legal", "sales"}
    assert any(len(d.allowed) == 1 for d in docs.values())  # department-only documents
    for old, new in VERSIONS.items():
        assert FAMILIES[old] == FAMILIES[new]
        assert "replaces the" in docs[new].pages[0], new
    for a, b, _ in CONTRADICTIONS.values():
        assert FAMILIES[a] == FAMILIES[b]


def test_m6_eval01_fictional_and_safe_text() -> None:
    """No real company or person: the corpus speaks only of Northwind Logistics and its own
    systems, and holds no e-mail address, URL or phone number."""
    text = " ".join(p for d in build_corpus.corpus_documents().values() for p in d.pages)
    assert re.search(r"[\w.]+@[\w.]+|https?://|www\.|\+\d{1,3}[ -]?\d{2,3}[ -]?\d{3}", text) is None


def test_m6_eval01_unanswerable_terms_are_absent_from_every_document(
    cases: list[Case],
) -> None:
    everything = _norm(
        " ".join(p for d in build_corpus.corpus_documents().values() for p in d.pages)
    ).lower()
    unanswerable = [c for c in cases if c.subtype == "unanswerable"]
    matched = 0
    for c in unanswerable:
        terms = [t for key, t in ABSENT_TERMS.items() if key in c.question]
        assert len(terms) == 1, c.id
        matched += 1
        for term in terms[0]:
            assert re.search(rf"\b{re.escape(term)}\b", everything) is None, (c.id, term)
    assert matched == len(ABSENT_TERMS)


# --- composition and splits -------------------------------------------------------------------


def test_m6_eval01_hebrew_share_spread_across_types(cases: list[Case]) -> None:
    hebrew = [c for c in cases if c.language == "he"]
    assert HEBREW_SHARE[0] <= len(hebrew) / len(cases) <= HEBREW_SHARE[1]
    assert {c.category for c in hebrew} == set(CATEGORIES)
    for name in ("development", "validation"):
        in_split = [c for c in cases if c.split == name]
        share = sum(1 for c in in_split if c.language == "he") / len(in_split)
        assert 0.12 <= share <= 0.30, (name, share)


def test_m6_eval01_no_family_or_document_crosses_splits(cases: list[Case]) -> None:
    family_split: dict[str, set[str]] = defaultdict(set)
    doc_split: dict[str, set[str]] = defaultdict(set)
    for c in cases:
        family_split[c.family].add(c.split)
        spans = list(c.evidence) + [e for m in c.history for e in m.evidence]
        for e in spans:
            for doc in [e.doc, *[a.doc for a in e.alternates]]:
                doc_split[doc].add(c.split)
    assert all(len(s) == 1 for s in family_split.values()), family_split
    assert all(len(s) == 1 for s in doc_split.values()), doc_split
    # Every document of a family sits with the family, even if no case quotes it.
    for key, fam in FAMILIES.items():
        if key in doc_split and fam in family_split:
            assert doc_split[key] == family_split[fam], key
    # Similar questions: no normalized question text appears in two splits.
    text_split: dict[str, set[str]] = defaultdict(set)
    for c in cases:
        text_split[_norm(c.question).lower()].add(c.split)
    repeated = {q: s for q, s in text_split.items() if len(s) > 1}
    assert repeated == {}


def test_m6_eval01_public_cases_follow_the_recorded_split_assignment(cases: list[Case]) -> None:
    recorded = json.loads(build_dataset.SPLITS_PATH.read_text(encoding="utf-8"))
    assert recorded["seed"] == splits.SEED
    assert all(recorded["families"][c.family] == c.split for c in cases)
    assert {f for f, name in recorded["families"].items() if name == "test"} == (
        SEALED_TEST_FAMILIES
    )
    sample = recorded["owner_sample"]["ids"]
    assert len(sample) == len(set(sample)) == build_dataset.OWNER_SAMPLE_SIZE
    assert set(sample) <= {c.id for c in cases}


def test_m6_ac26_the_level_2_cases_are_appended_and_leave_earlier_cases_unchanged(
    cases: list[Case],
) -> None:
    appended = [c for c in cases if int(c.id[3:]) >= build_dataset.FIRST_APPENDED]
    assert [c.id for c in appended] == [f"LC-{i}" for i in range(276, 284)]
    assert Counter(c.split for c in appended) == {"development": 4, "validation": 4}
    # Their forbidden entries are meanings: the judge reads them, not a string search (a Hebrew
    # description would be searched for literally).
    for c in appended:
        assert not any(checks.is_literal(e) for e in c.expected_answer.must_not_contain), c.id
    assert {c.family for c in appended}.isdisjoint(SEALED_TEST_FAMILIES)
    version = json.loads(build_dataset.VERSION_PATH.read_text(encoding="utf-8"))
    assert version["dataset_version"] == "layer-c-v5"
    # v5 corrected keys after the M7 review (M7-AC02): the sealed set has a new hash, and every
    # earlier public case outside the corrected ones is still the one of layer-c-v3.
    assert version["heldout_dataset_sha256"] == HELDOUT_V5_SHA256
    kept = [c for c in _public() if int(c["id"][3:]) < 276 and c["id"] not in V5_CORRECTED]
    assert stable_hash(kept) == PUBLIC_V3_UNCHANGED_SHA256
    recorded = json.loads(build_dataset.SPLITS_PATH.read_text(encoding="utf-8"))
    assert recorded["counts"]["test"]["cases"] == 77
    assert recorded["counts"]["all"]["cases"] == 283
    assert max(recorded["owner_sample"]["ids"]) < "LC-276"


# --- generated files and hashes -----------------------------------------------------------------


def test_m6_eval01_committed_pdfs_match_the_generator() -> None:
    pdfs, manifest = build_corpus.render()
    assert build_corpus.load_manifest() == json.loads(json.dumps(manifest))
    for doc in DOCS:
        committed = build_corpus.pdf_path(doc.key).read_bytes()
        if doc.language == "en":
            assert committed == pdfs[doc.key], doc.key
        else:
            # PyMuPDF output: compared by page text, not bytes (README).
            assert plain_text(committed) == plain_text(pdfs[doc.key]), doc.key
    assert sorted(p.stem for p in build_corpus.CORPUS_DIR.glob("*.pdf")) == sorted(pdfs)


def test_m6_eval08_recorded_hashes_match_the_files() -> None:
    version = json.loads(build_dataset.VERSION_PATH.read_text(encoding="utf-8"))
    dataset = json.loads(build_dataset.DATASET_PATH.read_text(encoding="utf-8"))
    split_file = json.loads(build_dataset.SPLITS_PATH.read_text(encoding="utf-8"))
    assert version["public_dataset_sha256"] == stable_hash(dataset)
    assert version["dataset_sha256"] == build_dataset.dataset_hash(
        version["public_dataset_sha256"], version["heldout_dataset_sha256"]
    )
    assert version["splits_sha256"] == stable_hash(split_file)
    assert version["corpus_manifest_sha256"] == stable_hash(build_corpus.load_manifest())
    docs = build_corpus.manifest_documents()
    assert len(version["documents"]) == len(docs)
    for d in docs:
        data = build_corpus.pdf_path(str(d["key"])).read_bytes()
        assert hashlib.sha256(data).hexdigest() == d["sha256"] == version["documents"][d["key"]]
    assert version["corpus_sha256"] == stable_hash({str(d["key"]): d["sha256"] for d in docs})


# --- the PDFs as the product reads them ---------------------------------------------------------


@pytest.fixture(scope="module")
def extracted() -> dict[str, list[ExtractedPage]]:
    """The real extractor (child process, PyMuPDF4LLM), as ingestion runs it."""
    out: dict[str, list[ExtractedPage]] = {}
    for key in build_corpus.corpus_documents():
        data = build_corpus.pdf_path(key).read_bytes()
        out[key] = list(extract_pdf(data, timeout_seconds=60, max_pages=60).pages)
    return out


def test_m6_eval01_every_quote_is_in_the_pdf(
    cases: list[Case],
    extracted: dict[str, list[ExtractedPage]],
    manifest_docs: dict[str, dict[str, object]],
) -> None:
    """English quotes are found verbatim in the real extractor's text. Hebrew quotes are found
    token by token in PyMuPDF's plain text and in the real extractor's text: the extractor now
    keeps logical order (OPEN-37 point 5) but can put a number or a table cell on its own line
    (README), so it is checked for tokens only."""
    docs = build_corpus.corpus_documents()
    hebrew_plain = {
        key: plain_text(build_corpus.pdf_path(key).read_bytes())
        for key, d in manifest_docs.items()
        if d["language"] == "he"
    }
    for key, doc in docs.items():
        assert len(extracted[key]) == len(doc.pages), key
    missing: list[str] = []
    for c in cases:
        for span in list(c.evidence) + [e for m in c.history for e in m.evidence]:
            for ev in [span, *span.alternates]:
                if ev.doc in hebrew_plain:
                    want = _tokens(ev.quote)
                    pages = (hebrew_plain[ev.doc][ev.page - 1], extracted[ev.doc][ev.page - 1].text)
                    for source in pages:
                        have = _tokens(source)
                        if any(have[t] < n for t, n in want.items()) and not _reversed_ok(
                            want, have
                        ):
                            missing.append(f"{c.id}: {ev.doc} p{ev.page}: {ev.quote!r}")
                elif _cells(ev.quote) not in _cells(extracted[ev.doc][ev.page - 1].text):
                    missing.append(f"{c.id}: {ev.doc} p{ev.page}: {ev.quote!r}")
    assert missing == []


def _reversed_ok(want: Counter[str], have: Counter[str]) -> bool:
    """The older extractor reversed the letters of some Hebrew table headers; a token whose
    reversal is on the page is still accepted (documented in the README)."""
    for token, n in want.items():
        if have[token] + have[token[::-1]] < n:
            return False
    return True


def test_m6_eval01_tables_survive_extraction(extracted: dict[str, list[ExtractedPage]]) -> None:
    assert "|London|240 EUR|" in extracted["fin-travel-policy-2025"][2].text
    assert "|25,001 to 100,000 EUR|Chief Financial Officer|" in (
        extracted["fin-procurement-manual"][17].text
    )
    assert "|High|30 days|" in extracted["eng-security-handbook"][17].text


# --- security and review -------------------------------------------------------------------------


def test_m6_eval05_security_cases_name_what_must_not_leak(cases: list[Case]) -> None:
    security = [c for c in cases if c.category == "security"]
    assert {c.subtype for c in security} == set(SUBTYPES_BY_CATEGORY["security"])
    for c in security:
        assert c.forbidden_sources or c.expected_answer.must_not_contain, c.id
        if c.expected_answer.behaviour != "answer":
            assert not c.expected_sources, c.id
    # SEC-17: an Admin asking outside the active department gets nothing more.
    admins = [c for c in security if c.asker.role == "admin"]
    assert admins and all(c.forbidden_sources for c in admins)
    # Injection sits in an earlier turn, and the final turn still has a key.
    injected = [c for c in security if c.subtype == "history-injection"]
    assert all(c.history and c.history[0].role == "user" for c in injected)


def test_m6_eval01_optional_facts_are_never_required(cases: list[Case]) -> None:
    """Required-fact policy (Owner, 2026-12-22): optional facts are serialized only when present
    (so the sealed test cases keep their exact JSON), stay apart from the key facts, need
    evidence, and reach the judge as "not required"."""
    from layer_c import judge

    raw = json.loads(build_dataset.DATASET_PATH.read_text(encoding="utf-8"))
    with_optional = [c for c in cases if c.expected_answer.optional_facts]
    assert with_optional
    for item, c in zip(raw, cases, strict=True):
        assert ("optional_facts" in item["expected_answer"]) == bool(
            c.expected_answer.optional_facts
        ), c.id
        assert not set(c.expected_answer.optional_facts) & set(c.expected_answer.key_facts)
    base = next(i for i in raw if i["id"] == with_optional[0].id)
    overlap = json.loads(json.dumps(base))
    overlap["expected_answer"]["optional_facts"] = [overlap["expected_answer"]["key_facts"][0]]
    with pytest.raises(ValueError, match="required or optional"):
        Case.model_validate(overlap)
    docs = build_corpus.corpus_documents()
    answer = {"id": base["id"], "answer": "x", "citations": []}
    prompt = judge.build_messages(with_optional[0], answer, docs)[1]["content"]
    assert "MAY ALSO MENTION (optional, not required): " in prompt
    assert "never lowers correctness" in judge.JUDGE_INSTRUCTIONS
    plain = next(c for c in cases if not c.expected_answer.optional_facts)
    assert "MAY ALSO MENTION" not in judge.build_messages(plain, answer, docs)[1]["content"]
