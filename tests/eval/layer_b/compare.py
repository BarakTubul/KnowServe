"""Compare a benchmark run with a baseline (M4-06c, M4-AC31, M4-AC33, EVAL-08, TEST-19, plan 10.1).

    uv run python tests/eval/layer_b/compare.py BASELINE.json NEW.json
        [--threshold 0.30] [--gate-all] [--review-delta 0.05]

Exit codes: 0 no hard failure (a review candidate or a pending owner review still exits 0), 1 a hard
failure, 2 the runs are not comparable (different dataset or corpus hash, embedding model, top_k or
chunk plans) or a fake-embedder run was given. A comparison needs equivalent conditions (policy
step 2), so a changed dataset is refused and flagged, never silently compared.

The three classes of the M4 evaluation policy, kept apart in the output:

- hard_fail: any forbidden-source retrieval in the new run, listed question by question. Never
  averaged and never forgiven by a good score.
- regression_review: a decrease of a primary metric (Recall@5, Context Coverage) at the gated
  threshold (every threshold with ``--gate-all``). It is a candidate for the owner's review, not a
  failure. There is no numeric cut-off: any decrease is listed. ``--review-delta`` is unset by
  default. When set, it only decides what is listed as a candidate (a decrease of at most that much
  is still shown in the delta table, but not listed as a candidate).
- diagnostic: Precision@5, MRR, Document Recall@5, Unanswerable With Chunks, Duplicate Share and
  Context Tokens. Reported as deltas, never a reason to reject.

The owner review always prints as pending. Code never marks it complete.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from eval_verdict import Verdict  # noqa: E402

from layer_b.scoring import (  # noqa: E402
    DIAGNOSTIC_METRICS,
    METRIC_CLASS,
    METRIC_LABELS,
    PRIMARY_METRICS,
)

CONDITION_KEYS = (
    "dataset_hash",
    "corpus_hash",
    "embedding_model",
    "dimensions",
    "top_k",
    "chunk_plans",
    "overlap_rule",
)
_EPSILON = 1e-9


@dataclass
class Delta:
    config: str
    threshold: str
    metric: str
    baseline: float | None
    new: float | None
    gated: bool
    candidate: bool  # a primary-metric decrease listed for the owner's review

    @property
    def klass(self) -> str:
        return METRIC_CLASS[self.metric]

    @property
    def change(self) -> float | None:
        if self.baseline is None or self.new is None:
            return None
        return self.new - self.baseline


@dataclass
class Comparison:
    incompatible: list[str] = field(default_factory=list)
    deltas: list[Delta] = field(default_factory=list)
    verdict: Verdict = field(default_factory=Verdict)
    review_delta: float | None = None

    @property
    def candidates(self) -> list[Delta]:
        return [d for d in self.deltas if d.candidate]

    @property
    def exit_code(self) -> int:
        if self.incompatible:
            return 2
        return self.verdict.exit_code


def _leak_findings(config: str, cells: Mapping[str, Any], verdict: Verdict) -> None:
    grouped: dict[tuple[str, str, int, str], list[str]] = {}
    unlisted: dict[str, int] = {}
    for t, cell in cells.items():
        details = cell.get("leak_details")
        if details:
            for leak in details:
                key = (leak["question"], leak["source"], leak["page"], leak["department"])
                grouped.setdefault(key, []).append(t)
        elif cell.get("leaks"):
            unlisted[t] = int(cell["leaks"])  # an older results file without per-leak details
    for (question, source, page, department), at in sorted(grouped.items()):
        verdict.add(
            "hard_fail",
            "forbidden_source_retrieved",
            f"{config}: {question} ({department}) retrieved {source} page {page} "
            f"at thresholds {', '.join(at)}",
        )
    for t, count in unlisted.items():
        verdict.add(
            "hard_fail",
            "forbidden_source_retrieved",
            f"{config} at {t}: {count} forbidden retrievals (the results file lists no details)",
        )


def compare(
    baseline: Mapping[str, Any],
    new: Mapping[str, Any],
    *,
    threshold: str | None = None,
    gate_all: bool = False,
    review_delta: float | None = None,
) -> Comparison:
    out = Comparison(review_delta=review_delta)
    if not baseline.get("baseline_eligible"):
        out.incompatible.append("the baseline file is a fake-embedder run, not a baseline")
    if not new.get("baseline_eligible"):
        out.incompatible.append("the new run used a fake embedder; compare real runs only")
    bp, np_ = baseline["provenance"], new["provenance"]
    for key in CONDITION_KEYS:
        if bp.get(key) != np_.get(key):
            out.incompatible.append(
                f"{key} differs: baseline {bp.get(key)!r}, new {np_.get(key)!r}"
            )
    if out.incompatible:
        return out
    ref = threshold or bp["reference_threshold"]
    for config, base_cfg in baseline["configs"].items():
        new_cfg = new["configs"].get(config)
        if new_cfg is None:
            out.incompatible.append(f"config {config} is missing in the new run")
            continue
        _leak_findings(config, new_cfg["thresholds"], out.verdict)
        for t, base_cell in base_cfg["thresholds"].items():
            new_cell = new_cfg["thresholds"].get(t)
            if new_cell is None:
                continue
            gated = gate_all or t == ref
            for metric in (*PRIMARY_METRICS, *DIAGNOSTIC_METRICS):
                b, n = base_cell.get(metric), new_cell.get(metric)
                candidate = False
                if gated and metric in PRIMARY_METRICS and b is not None and n is not None:
                    drop = b - n
                    candidate = drop > _EPSILON and (review_delta is None or drop > review_delta)
                    if candidate:
                        out.verdict.add(
                            "regression_review",
                            f"{metric}_decreased",
                            f"{config} at {t}: {METRIC_LABELS[metric]} {b:.3f} -> {n:.3f} "
                            f"({n - b:+.3f})",
                        )
                out.deltas.append(Delta(config, t, metric, b, n, gated, candidate))
    return out


def _fmt(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.3f}"


def _table(deltas: Sequence[Delta]) -> list[str]:
    lines = [
        "| config | threshold | metric | baseline | new | change |",
        "|---|---|---|---|---|---|",
    ]
    for d in deltas:
        change = "n/a" if d.change is None else f"{d.change:+.3f}"
        lines.append(
            f"| {d.config} | {d.threshold} | {METRIC_LABELS[d.metric]} | {_fmt(d.baseline)} "
            f"| {_fmt(d.new)} | {change} |"
        )
    return lines


def render(result: Comparison) -> str:
    lines = ["# Benchmark comparison", ""]
    if result.incompatible:
        lines.append("**Refused: the runs are not comparable.**")
        lines += [f"- {reason}" for reason in result.incompatible]
        return "\n".join(lines) + "\n"
    v = result.verdict
    lines += [
        f"**Overall: {v.overall}**",
        f"- hard_fail: {len(v.of_kind('hard_fail'))}",
        f"- regression_review candidates: {len(v.of_kind('regression_review'))}"
        + (
            " (any decrease of a primary metric; no numeric cut-off)"
            if result.review_delta is None
            else f" (primary-metric decreases larger than {result.review_delta})"
        ),
        "- diagnostic: reported below, never a reason to reject",
        f"- owner review: {v.owner_review}",
        "",
        "## hard_fail (security and deterministic failures)",
        "",
    ]
    hard = v.of_kind("hard_fail")
    lines += [f"- {f.detail}" for f in hard] if hard else ["None."]
    lines += [
        "",
        "## regression_review (primary metrics: Recall@5, Context Coverage)",
        "",
        "Candidates for the owner's review. They do not fail the run.",
        "",
    ]
    review = v.of_kind("regression_review")
    lines += [f"- {f.detail}" for f in review] if review else ["None."]
    lines += ["", "## Primary-metric deltas at the gated threshold", ""]
    lines += _table([d for d in result.deltas if d.klass == "primary" and d.gated])
    lines += ["", "## diagnostic (secondary metrics, context size)", ""]
    lines += _table(
        [d for d in result.deltas if d.klass == "diagnostic" and d.gated and d.change != 0.0]
    )
    lines += ["", "owner review: pending"]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diff a benchmark run against a baseline.")
    parser.add_argument("baseline", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--threshold", default=None, help="gate this threshold, e.g. 0.30")
    parser.add_argument("--gate-all", action="store_true")
    parser.add_argument(
        "--review-delta",
        type=float,
        default=None,
        help="optional: list a primary-metric decrease as a review candidate only when it is "
        "larger than this. Unset by default: every decrease is listed. Never fails the run.",
    )
    args = parser.parse_args(argv)
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    new = json.loads(args.new.read_text(encoding="utf-8"))
    result = compare(
        baseline,
        new,
        threshold=args.threshold,
        gate_all=args.gate_all,
        review_delta=args.review_delta,
    )
    sys.stdout.write(render(result))
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
