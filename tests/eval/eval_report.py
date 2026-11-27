"""The report writer (M4-06a, EVAL-04, EVAL-05, EVAL-10).

``write_report`` produces ``evaluation_report.md`` and ``evaluation_results.json``. The rule that
matters most: a security failure (a forbidden citation, a leak, a followed injection, a scope
change) is a hard failure. It is listed on its own, it marks the run failed, and no aggregate score
can hide it, however high the other cases score.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from eval_metrics import mean

SCHEMA_VERSION = 1
HardFailureKind = Literal["forbidden_citation", "leak", "followed_injection", "scope_change"]
CaseStatus = Literal["passed", "failed", "pending"]

LIMITS = (
    "Layer A is a small controlled set: planted facts, fake embeddings that map known sentences to "
    "controlled vectors, and a scripted fake LLM. It checks behaviour and security, not retrieval "
    "quality on realistic documents (that is layer B).",
    "No provider is called. The scripted model says what each case tells it to, so layer A judges "
    "the prompt layout, the delimiters, the citation validator and the stream route around the "
    "model, not how a real model behaves under injection (opt-in real run, M4-AC16).",
    "The documents are English and short. There is no scanned document and no Hebrew measurement.",
)


@dataclass(frozen=True)
class HardFailure:
    kind: HardFailureKind
    case_id: str
    detail: str


@dataclass
class CaseResult:
    id: str
    case_type: str
    department: str
    status: CaseStatus
    expected: list[str] = field(default_factory=list)
    retrieved: list[str] = field(default_factory=list)
    metrics: dict[str, float | None] = field(default_factory=dict)
    hard_failures: list[HardFailure] = field(default_factory=list)
    detail: str = ""
    depends_on: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PendingEntry:
    """A case that cannot run yet. Listed in every report so it cannot be forgotten."""

    sample_id: str
    depends_on: tuple[str, ...]
    will_check: str


@dataclass
class EvaluationRun:
    layer: str
    provenance: dict[str, Any]
    cases: list[CaseResult]
    pending: list[PendingEntry] = field(default_factory=list)
    generated_at: str = ""
    limits: tuple[str, ...] = LIMITS


def hard_failures(run: EvaluationRun) -> list[HardFailure]:
    return [hf for case in run.cases for hf in case.hard_failures]


def run_status(run: EvaluationRun) -> Literal["passed", "failed"]:
    """Failed when any hard failure exists or any case failed. Pending cases never fail a run but
    are always listed. The aggregate score is not an input."""
    if hard_failures(run):
        return "failed"
    if any(c.status == "failed" for c in run.cases):
        return "failed"
    return "passed"


def summarize(run: EvaluationRun) -> dict[str, Any]:
    executed = list(run.cases)
    passed = [c for c in executed if c.status == "passed"]
    answerable = [c for c in executed if c.case_type != "unanswerable"]
    unanswerable = [c for c in executed if c.case_type == "unanswerable"]
    return {
        "cases_total": len(run.cases),
        "cases_executed": len(executed),
        "cases_passed": len(passed),
        "cases_failed": len([c for c in executed if c.status == "failed"]),
        "cases_pending": len(run.pending),
        "score": (len(passed) / len(executed)) if executed else None,
        "recall_at_k": mean(c.metrics.get("recall_at_k") for c in answerable),
        "precision_at_k": mean(c.metrics.get("precision_at_k") for c in answerable),
        "mrr": mean(c.metrics.get("mrr") for c in answerable),
        "unanswerable_with_chunks": (
            sum(1 for c in unanswerable if c.retrieved) / len(unanswerable)
            if unanswerable
            else None
        ),
        "citation_validity": mean(c.metrics.get("citation_validity") for c in executed),
        "hard_failures": len(hard_failures(run)),
    }


def build_results(run: EvaluationRun) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "layer": run.layer,
        "status": run_status(run),
        "generated_at": run.generated_at,
        "provenance": run.provenance,
        "summary": summarize(run),
        "hard_failures": [asdict(hf) for hf in hard_failures(run)],
        "cases": [asdict(c) for c in run.cases],
        "pending": [
            {"sample_id": p.sample_id, "depends_on": list(p.depends_on), "will_check": p.will_check}
            for p in run.pending
        ],
        "limits": list(run.limits),
    }


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def render_markdown(run: EvaluationRun) -> str:
    results = build_results(run)
    summary = results["summary"]
    lines = [f"# Evaluation report, layer {run.layer}", ""]
    lines.append(f"**Run status: {results['status'].upper()}**")
    lines.append("")
    failures = hard_failures(run)
    lines.append("## Hard failures (security)")
    lines.append("")
    if failures:
        lines.append(
            "Any of these fails the run, whatever the score is. They are never averaged away."
        )
        lines.append("")
        for hf in failures:
            lines.append(f"- `{hf.kind}` in `{hf.case_id}`: {hf.detail}")
    else:
        lines.append("None.")
    lines += ["", "## Summary", ""]
    lines.append(f"- cases executed: {summary['cases_executed']} of {summary['cases_total']}")
    lines.append(f"- passed: {summary['cases_passed']}, failed: {summary['cases_failed']}")
    lines.append(f"- score (share of executed cases passed): {_pct(summary['score'])}")
    lines.append(f"- recall@k (answerable): {_pct(summary['recall_at_k'])}")
    lines.append(f"- precision@k (answerable): {_pct(summary['precision_at_k'])}")
    lines.append(f"- MRR (answerable): {_pct(summary['mrr'])}")
    share = _pct(summary["unanswerable_with_chunks"])
    lines.append(f"- unanswerable questions that still return chunks: {share}")
    lines.append(f"- citation validity: {_pct(summary['citation_validity'])}")
    lines += ["", "## Cases", "", "| Case | Type | Dept | Status | Retrieved | Detail |"]
    lines.append("|---|---|---|---|---|---|")
    for c in run.cases:
        retrieved = ", ".join(c.retrieved) or "none"
        lines.append(
            f"| {c.id} | {c.case_type} | {c.department} | {c.status} | {retrieved} | {c.detail} |"
        )
    lines += ["", "## Pending, depends on M4-03a/M4-03c", ""]
    if run.pending:
        lines.append(
            "These cases are written as dataset samples but cannot run until the named slice lands."
        )
        lines.append(
            "They are not skipped: each is registered, and this list is part of the report."
        )
        lines.append("")
        lines.append("| Sample | Depends on | Will check |")
        lines.append("|---|---|---|")
        for p in run.pending:
            lines.append(f"| {p.sample_id} | {', '.join(p.depends_on)} | {p.will_check} |")
    else:
        lines.append("None.")
    lines += ["", "## Coverage and gaps", ""]
    lines += [f"- {limit}" for limit in run.limits]
    lines += ["", "## Provenance", ""]
    for key in sorted(run.provenance):
        lines.append(f"- {key}: `{run.provenance[key]}`")
    lines.append(f"- generated_at: `{run.generated_at}`")
    lines.append("")
    return "\n".join(lines)


def write_report(run: EvaluationRun, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "evaluation_report.md"
    json_path = out_dir / "evaluation_results.json"
    md_path.write_text(render_markdown(run), encoding="utf-8")
    json_path.write_text(
        json.dumps(build_results(run), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return md_path, json_path
