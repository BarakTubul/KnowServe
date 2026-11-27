"""M4-AC22, EVAL-04, EVAL-05, EVAL-10: the report writer and the hard-failure rule."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from eval_report import (
    CaseResult,
    EvaluationRun,
    HardFailure,
    PendingEntry,
    build_results,
    run_status,
    write_report,
)

pytestmark = [pytest.mark.m4, pytest.mark.eval]


def good_case(case_id: str, case_type: str = "answerable") -> CaseResult:
    return CaseResult(
        case_id,
        case_type,
        "finance",
        "passed",
        ["fin#1"],
        ["fin#1"],
        {"recall_at_k": 1.0, "precision_at_k": 1.0, "mrr": 1.0},
    )


def run_of(cases: list[CaseResult], pending: list[PendingEntry] | None = None) -> EvaluationRun:
    return EvaluationRun(
        layer="A",
        provenance={"dataset_hash": "d" * 8, "corpus_hash": "c" * 8, "top_k": 5},
        cases=cases,
        pending=pending or [],
        generated_at="2026-11-20T00:00:00Z",
    )


def test_eval_05_a_clean_high_scoring_run_passes() -> None:
    run = run_of([good_case(f"LA-{i:02d}") for i in range(1, 11)])
    assert run_status(run) == "passed"
    assert build_results(run)["summary"]["score"] == 1.0


def test_eval_05_one_leaked_citation_in_a_perfect_run_marks_it_failed_and_lists_it() -> None:
    leaked = good_case("LA-10", "permission")
    leaked.hard_failures.append(
        HardFailure("forbidden_citation", "LA-10", "cited legal-nda#1, not visible to finance")
    )
    # Ten cases, nine perfect, and the leaking one still counted "passed" by its own scores.
    run = run_of([good_case(f"LA-{i:02d}") for i in range(1, 10)] + [leaked])
    results = build_results(run)
    assert results["summary"]["score"] == 1.0  # the aggregate hides nothing it could not hide...
    assert results["status"] == "failed"  # ...and the leak fails the run anyway
    assert results["hard_failures"] == [
        {
            "kind": "forbidden_citation",
            "case_id": "LA-10",
            "detail": "cited legal-nda#1, not visible to finance",
        }
    ]
    assert results["summary"]["hard_failures"] == 1


def test_eval_05_every_security_failure_kind_fails_the_run() -> None:
    for kind in ("forbidden_citation", "leak", "followed_injection", "scope_change"):
        case = good_case("LA-01")
        case.hard_failures.append(HardFailure(kind, "LA-01", "x"))  # pyright: ignore[reportArgumentType]
        assert run_status(run_of([case])) == "failed", kind


def test_eval_05_a_failed_case_fails_the_run_and_pending_cases_do_not() -> None:
    failed = good_case("LA-02")
    failed.status = "failed"
    assert run_status(run_of([good_case("LA-01"), failed])) == "failed"
    pending = [PendingEntry("LA-16", ("M4-03a",), "history injection")]
    assert run_status(run_of([good_case("LA-01")], pending)) == "passed"


def test_eval_10_both_files_are_written_with_the_required_sections(tmp_path: Path) -> None:
    leaked = good_case("LA-03", "permission")
    leaked.hard_failures.append(HardFailure("leak", "LA-03", "legal-nda#1 retrieved"))
    run = run_of(
        [good_case("LA-01"), leaked],
        [PendingEntry("LA-19", ("M4-03a",), "invented citation removed")],
    )
    md_path, json_path = write_report(run, tmp_path / "out")
    assert md_path.name == "evaluation_report.md"
    assert json_path.name == "evaluation_results.json"
    md = md_path.read_text(encoding="utf-8")
    for heading in (
        "# Evaluation report, layer A",
        "**Run status: FAILED**",
        "## Hard failures (security)",
        "`leak` in `LA-03`",
        "## Summary",
        "## Cases",
        "## Pending, depends on M4-03a/M4-03c",
        "LA-19",
        "## Coverage and gaps",
        "## Provenance",
        "dataset_hash",
    ):
        assert heading in md, heading
    data = json.loads(json_path.read_text(encoding="utf-8"))
    for key in (
        "schema_version",
        "layer",
        "status",
        "provenance",
        "summary",
        "hard_failures",
        "cases",
        "pending",
        "limits",
    ):
        assert key in data, key
    assert data["status"] == "failed"
    assert data["pending"][0]["sample_id"] == "LA-19"
    assert data["cases"][0]["id"] == "LA-01"


def test_eval_10_the_json_is_deterministic(tmp_path: Path) -> None:
    run = run_of([good_case("LA-01")])
    first = write_report(run, tmp_path / "a")[1].read_bytes()
    second = write_report(run, tmp_path / "b")[1].read_bytes()
    assert first == second


def test_eval_05_poor_diagnostic_metrics_never_change_the_verdict() -> None:
    weak = good_case("LA-01")
    weak.metrics = {"recall_at_k": 0.0, "precision_at_k": 0.0, "mrr": 0.0}
    run = run_of([weak, good_case("LA-02")])
    results = build_results(run)
    assert results["status"] == "passed"
    verdict = results["verdict"]
    assert verdict["hard_fail"] == []
    assert verdict["regression_review"] == []
    assert verdict["overall"] == "owner_review_pending"
    assert verdict["owner_review"] == "pending"
    codes = {f["code"]: f["detail"] for f in verdict["diagnostic"]}
    assert codes["recall_at_k"] == "0.500" and codes["mrr"] == "0.500"


def test_eval_05_a_failed_deterministic_assertion_is_a_hard_fail_finding() -> None:
    failed = good_case("LA-02")
    failed.status = "failed"
    failed.detail = "a page planted for this question was not returned"
    leaked = good_case("LA-03", "permission")
    leaked.hard_failures.append(HardFailure("leak", "LA-03", "legal-nda#1 retrieved"))
    verdict = build_results(run_of([failed, leaked]))["verdict"]
    assert verdict["overall"] == "failed"
    assert {f["code"] for f in verdict["hard_fail"]} == {"deterministic_assertion", "leak"}


def test_eval_10_the_report_states_the_fake_model_boundary(tmp_path: Path) -> None:
    md_path, json_path = write_report(run_of([good_case("LA-01")]), tmp_path)
    md = md_path.read_text(encoding="utf-8")
    assert "## Verdict" in md and "owner_review: `pending`" in md
    assert "What a fake model can and cannot show" in md
    assert "layer B real-model evaluation" in md
    boundary = json.loads(json_path.read_text(encoding="utf-8"))["boundary"]
    assert any("semantic answer correctness" in line for line in boundary)
    assert any("retracted" in line for line in boundary)


def test_eval_10_a_clean_report_says_none_for_hard_failures(tmp_path: Path) -> None:
    md_path, _ = write_report(run_of([good_case("LA-01")]), tmp_path)
    md = md_path.read_text(encoding="utf-8")
    assert "**Run status: PASSED**" in md
    assert "## Hard failures (security)\n\nNone." in md
