"""M4-06b (M4-AC31, EVAL-01, EVAL-11): the layer B corpus and dataset, verification step 1.

Step 1 is done here: every evidence quote is on the stated page (authored text and text extracted
from the generated PDF by the real extractor), every expected document is visible to the asking
department, every forbidden one is not, and every unanswerable question has none of its key terms
in any document. Steps 2 and 3 (independent reviewer, Owner sample) are recorded in
``layer_b/review_records.py``, and the tests below keep that record complete and consistent.
"""

from __future__ import annotations

import json
import re

import pytest
from eval_schema import CASE_TYPES, check_against_corpus
from layer_b import build_corpus, build_dataset
from layer_b.questions import QUESTIONS

from knowserve_core.chunking import chunk_pages
from knowserve_core.pdf_extraction import ExtractedPage, extract_pdf

pytestmark = [pytest.mark.m4, pytest.mark.eval]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("*", "")).strip()


@pytest.fixture(scope="module")
def extracted() -> dict[str, list[ExtractedPage]]:
    out: dict[str, list[ExtractedPage]] = {}
    for key in build_corpus.corpus_documents():
        data = build_corpus.pdf_path(key).read_bytes()
        out[key] = list(extract_pdf(data, timeout_seconds=60, max_pages=60).pages)
    return out


def test_m4_ac31_size_and_coverage_of_the_set() -> None:
    samples = build_dataset.load_dataset()
    docs = build_corpus.corpus_documents()
    assert 8 <= len(docs) <= 12
    assert len(samples) >= 60
    assert {s.case_type for s in samples} == set(CASE_TYPES)
    unanswerable = [s for s in samples if s.case_type == "unanswerable"]
    assert len(unanswerable) >= 12
    assert max(len(d.pages) for d in docs.values()) >= 20
    assert any(len(set(s.department for s in samples)) == 5 for _ in [0])
    assert {s.verified_by for s in samples} == {"claude-code"}


def test_m4_ac31_dataset_is_consistent_with_the_corpus() -> None:
    samples = build_dataset.load_dataset()
    assert check_against_corpus(samples, build_corpus.corpus_documents()) == []


def test_m4_ac31_committed_files_match_the_generators() -> None:
    pdfs, manifest = build_corpus.render()
    for key, data in pdfs.items():
        assert build_corpus.pdf_path(key).read_bytes() == data, key
    assert build_corpus.load_manifest() == json.loads(json.dumps(manifest))
    committed = json.loads(build_dataset.DATASET_PATH.read_text(encoding="utf-8"))
    assert committed == json.loads(json.dumps(build_dataset.render_dataset()))
    verification = json.loads(build_dataset.VERIFICATION_PATH.read_text(encoding="utf-8"))
    assert verification == json.loads(json.dumps(build_dataset.build_verification()))


def test_m4_ac31_every_quote_is_on_its_page_of_the_extracted_pdf(
    extracted: dict[str, list[ExtractedPage]],
) -> None:
    docs = build_corpus.corpus_documents()
    for key, doc in docs.items():
        assert len(extracted[key]) == len(doc.pages), key
    missing: list[str] = []
    for sample in build_dataset.load_dataset():
        for span in sample.evidence:
            for ev in [span, *span.alternates]:
                page = _norm(extracted[ev.doc][ev.page - 1].text)
                if _norm(ev.quote) not in page:
                    missing.append(f"{sample.id}: {ev.doc} p{ev.page}: {ev.quote!r}")
    assert missing == []


def test_m4_ac31_table_text_survives_extraction(extracted: dict[str, list[ExtractedPage]]) -> None:
    """The plan asks M4-06b to check this first. It does: cells arrive as markdown table cells, so
    table questions are written, and their quotes are single cells."""
    budget = extracted["fin-budget-process"][1].text
    assert "|Department head|" in budget
    assert "|1,001 to 10,000 USD|" in budget
    discount = extracted["sales-discount-policy"][1].text
    assert "|Sales director|" in discount


def test_m4_ac31_unanswerable_terms_are_absent_from_every_document() -> None:
    everything = " ".join(
        _norm(page).lower() for d in build_corpus.corpus_documents().values() for page in d.pages
    )
    unanswerable = [q for q in QUESTIONS if q.case == "unanswerable"]
    assert unanswerable and all(q.absent_terms for q in unanswerable)
    for q in unanswerable:
        for term in q.absent_terms:
            assert re.search(rf"\b{re.escape(term.strip().lower())}\b", everything) is None, (
                q.id,
                term,
            )


def test_m4_ac31_the_handbook_yields_many_chunks_and_size_matters(
    extracted: dict[str, list[ExtractedPage]],
) -> None:
    pages = extracted["hr-handbook"]
    at = {
        size: len(chunk_pages(pages, chunk_size_tokens=size, chunk_overlap_tokens=size // 8))
        for size in (256, 512, 768)
    }
    assert at[512] >= 20
    assert at[256] > at[512] >= at[768]


def test_m4_ac31_independent_reviewer_and_owner_results_are_recorded() -> None:
    from layer_b import review_records

    verification = build_dataset.build_verification()
    samples = verification["samples"]
    assert isinstance(samples, dict)
    known = {q.id for q in QUESTIONS}
    in_scope = {q.id for q in QUESTIONS if q.case in build_dataset.REVIEW_CASE_TYPES}
    # Step 2: every in-scope question has a recorded independent check, and nothing else does.
    assert set(review_records.STEP2_RESULTS) == in_scope
    assert not set(review_records.STEP2_EXTRA_CHECKS) & in_scope
    assert set(review_records.STEP2_EXTRA_CHECKS) <= known
    for qid, v in samples.items():
        step2 = v["step2_independent_reviewer"]
        if qid in in_scope:
            assert step2.startswith("verified ") and "independent-reviewer" in step2, qid
        else:
            assert step2.startswith("not requested"), qid
    # Step 3: exactly the sampled questions are accepted by the Owner, on the recorded date.
    assert set(review_records.OWNER_SAMPLE) <= known
    for qid, v in samples.items():
        if qid in review_records.OWNER_SAMPLE:
            expected = f"accepted by owner {review_records.OWNER_REVIEW_DATE}"
            assert v["step3_owner"].startswith(expected), qid
        else:
            assert v["step3_owner"] == "not sampled", qid
    assert all(r.startswith("Accept") for r in review_records.OWNER_SAMPLE.values())


def test_m4_ac31_review_sheet_matches_the_dataset() -> None:
    from layer_b import render_review_sheet

    sheet = render_review_sheet.SHEET_PATH.read_text(encoding="utf-8")
    assert sheet == render_review_sheet.render()
    from layer_b import review_records

    assert len(set(render_review_sheet.SAMPLE_IDS)) == len(render_review_sheet.SAMPLE_IDS) >= 14
    assert set(render_review_sheet.SAMPLE_IDS) == set(review_records.OWNER_SAMPLE)
