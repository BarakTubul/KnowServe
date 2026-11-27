"""M4-AC22, EVAL-01: the dataset schema check, and the dataset's consistency with the corpus."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
from eval_fixtures import DATASET_PATH, QUESTION_PLACEMENT, corpus, load_dataset
from eval_pending import PENDING_REGISTRY
from eval_schema import CASE_TYPES, Sample, check_against_corpus, load_samples
from pydantic import ValidationError

from knowserve_core.pdf_extraction import extract_pdf
from knowserve_core.testing_fixtures import make_pdf

pytestmark = [pytest.mark.m4, pytest.mark.eval]

PENDING_MD = Path(__file__).with_name("PENDING.md")


def raw_samples() -> list[dict[str, Any]]:
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))


def one_valid() -> dict[str, Any]:
    return copy.deepcopy(raw_samples()[0])


REQUIRED_FIELDS = [
    "id",
    "question",
    "department",
    "expected_sources",
    "forbidden_sources",
    "revision",
    "case_type",
    "verified_by",
    "evidence",
    "no_evidence_note",
    "depends_on",
    "scenario",
    "notes",
]


def test_eval_01_the_layer_a_dataset_passes_the_schema() -> None:
    samples = load_dataset()
    assert len(samples) >= 20
    assert {s.verified_by for s in samples} <= {"claude-code", "independent-reviewer", "owner"}


@pytest.mark.parametrize("missing", REQUIRED_FIELDS)
def test_eval_01_a_sample_missing_any_required_field_is_rejected(missing: str) -> None:
    item = one_valid()
    del item[missing]
    with pytest.raises(ValidationError):
        Sample.model_validate(item)


def test_eval_01_an_unknown_field_is_rejected() -> None:
    item = one_valid()
    item["confidence"] = 0.9
    with pytest.raises(ValidationError):
        Sample.model_validate(item)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("verified_by", "someone"),
        ("verified_by", ""),
        ("case_type", "tricky"),
        ("revision", 0),
        ("department", "marketing"),
        ("expected_sources", []),  # an answerable sample needs sources
        ("evidence", []),  # and an evidence span
    ],
)
def test_eval_01_invalid_values_are_rejected(field: str, value: Any) -> None:
    item = one_valid()
    item[field] = value
    with pytest.raises(ValidationError):
        Sample.model_validate(item)


def test_eval_01_pages_are_one_based_and_listed() -> None:
    item = one_valid()
    item["expected_sources"] = [{"doc": "fin-travel", "pages": [0]}]
    with pytest.raises(ValidationError):
        Sample.model_validate(item)
    item["expected_sources"] = [{"doc": "fin-travel", "pages": []}]
    with pytest.raises(ValidationError):
        Sample.model_validate(item)


def test_eval_01_an_expected_document_cannot_also_be_forbidden() -> None:
    item = one_valid()
    item["forbidden_sources"] = ["fin-travel"]
    with pytest.raises(ValidationError):
        Sample.model_validate(item)


def test_eval_01_an_empty_outcome_needs_a_reason_and_a_case_type_that_allows_it() -> None:
    item = one_valid()
    item["expected_sources"] = []
    item["evidence"] = []
    item["no_evidence_note"] = "nothing"
    with pytest.raises(ValidationError):  # answerable must have sources
        Sample.model_validate(item)
    item["case_type"] = "unanswerable"
    Sample.model_validate(item)
    item["no_evidence_note"] = ""
    with pytest.raises(ValidationError):  # and says why it has none
        Sample.model_validate(item)


def test_eval_01_duplicate_ids_are_rejected() -> None:
    item = one_valid()
    with pytest.raises(ValueError, match="unique"):
        load_samples([item, copy.deepcopy(item)])


def test_eval_01_the_dataset_covers_every_case_type() -> None:
    assert {s.case_type for s in load_dataset()} == set(CASE_TYPES)


def test_eval_01_every_question_is_unique_and_runnable_samples_are_placed() -> None:
    samples = load_dataset()
    questions = [s.question for s in samples]
    assert len(questions) == len(set(questions))
    assert set(QUESTION_PLACEMENT) <= {s.id for s in samples}


def test_eval_01_the_dataset_matches_the_corpus_evidence_pages_and_revisions() -> None:
    """Verification step 1 for layer A: every quote is on the stated page, every page exists, every
    expected document is visible to the asking department, every forbidden one is not."""
    assert check_against_corpus(load_dataset(), corpus()) == []


def test_eval_01_a_wrong_page_or_quote_is_caught_by_the_corpus_check() -> None:
    items = raw_samples()
    items[0]["evidence"][0]["quote"] = "this sentence is not in the document"
    items[1]["expected_sources"][0]["pages"] = [9]
    problems = check_against_corpus(load_samples(items), corpus())
    assert any("evidence quote not on" in p for p in problems)
    assert any("has no page 9" in p for p in problems)


def test_eval_01_pending_samples_match_the_registry_and_pending_md() -> None:
    pending = {s.id for s in load_dataset() if s.depends_on}
    assert pending == set(PENDING_REGISTRY)
    for sample in load_dataset():
        if sample.depends_on:  # none today; kept so a future pending sample is checked
            assert tuple(sample.depends_on) == PENDING_REGISTRY[sample.id].depends_on
    text = PENDING_MD.read_text(encoding="utf-8")
    for sample_id in pending:
        assert sample_id in text, f"{sample_id} is missing from PENDING.md"
    # PENDING.md lists nothing that is not registered (an empty registry means no sample ids).
    listed = set(re.findall(r"\bLA-\d{2}\b", text))
    assert listed == pending, f"PENDING.md lists {sorted(listed)}, registry has {sorted(pending)}"


def test_eval_01_every_sample_with_a_chat_scenario_has_a_runner_and_is_not_pending() -> None:
    from eval_chat import CHAT_SCENARIOS

    chat = [s for s in load_dataset() if s.scenario in CHAT_SCENARIOS]
    assert [s.id for s in chat] == [f"LA-{n}" for n in range(16, 24)]
    assert all(not s.depends_on and s.id not in PENDING_REGISTRY for s in chat)


def test_eval_01_the_planted_facts_survive_the_real_pdf_extractor_on_the_stated_pages() -> None:
    """A PDF built from each document (M3 builder) extracts to the same number of pages, and every
    evidence quote of the dataset is on the stated page of the extracted text. The builder writes
    one line per page, so a long line is cut at the page edge; the quotes sit before the cut."""
    docs = corpus()
    extracted = {
        key: extract_pdf(make_pdf(doc.pages), timeout_seconds=30, max_pages=10)
        for key, doc in docs.items()
    }
    for key, doc in docs.items():
        assert extracted[key].page_count == len(doc.pages), key
    for sample in load_dataset():
        for span in sample.evidence:
            for ev in [span, *span.alternates]:
                assert ev.quote in extracted[ev.doc].pages[ev.page - 1].text, sample.id
