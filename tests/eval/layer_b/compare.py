"""Compare a benchmark run with a baseline (M4-06c, M4-AC31, M4-AC33, EVAL-08, TEST-19, plan 10.1).

    uv run python tests/eval/layer_b/compare.py BASELINE.json NEW.json [--tolerance 0.02]
        [--threshold 0.30] [--gate-all]

Exit codes: 0 no regression beyond the tolerance, 1 regression or a security failure, 2 the runs
are not comparable (different dataset or corpus hash, embedding model, top_k or chunk plans) or a
fake-embedder run was given. A comparison needs equivalent conditions (policy step 2), so a changed
dataset is refused and flagged, never silently compared.

Gated metrics, at the reference threshold (all thresholds with ``--gate-all``):

- higher is better: recall@k, document recall, precision@k, MRR, context coverage. A drop larger
  than the tolerance is a regression.
- lower is better: the share of unanswerable questions that still return chunks, and duplicate
  retrieval. A rise larger than the tolerance is a regression.
- context tokens per question is reported only (a cost trade-off for the Owner to weigh).
- any forbidden-document retrieval (``leaks`` above zero) is a regression whatever the tolerance.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HIGHER_IS_BETTER = ("recall_at_k", "doc_recall_at_k", "precision_at_k", "mrr", "context_coverage")
LOWER_IS_BETTER = ("unanswerable_with_chunks", "duplicate_share")
REPORT_ONLY = ("context_tokens_per_question",)
CONDITION_KEYS = (
    "dataset_hash",
    "corpus_hash",
    "embedding_model",
    "dimensions",
    "top_k",
    "chunk_plans",
    "overlap_rule",
)


@dataclass
class Delta:
    config: str
    threshold: str
    metric: str
    baseline: float | None
    new: float | None
    gated: bool
    regression: bool

    @property
    def change(self) -> float | None:
        if self.baseline is None or self.new is None:
            return None
        return self.new - self.baseline


@dataclass
class Comparison:
    incompatible: list[str] = field(default_factory=list)
    deltas: list[Delta] = field(default_factory=list)
    leaks: list[str] = field(default_factory=list)

    @property
    def regressions(self) -> list[Delta]:
        return [d for d in self.deltas if d.regression]

    @property
    def exit_code(self) -> int:
        if self.incompatible:
            return 2
        return 1 if (self.regressions or self.leaks) else 0


def compare(
    baseline: Mapping[str, Any],
    new: Mapping[str, Any],
    *,
    tolerance: float = 0.02,
    threshold: str | None = None,
    gate_all: bool = False,
) -> Comparison:
    out = Comparison()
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
        for t, base_cell in base_cfg["thresholds"].items():
            new_cell = new_cfg["thresholds"].get(t)
            if new_cell is None:
                continue
            gated = gate_all or t == ref
            if new_cell["leaks"]:
                out.leaks.append(f"{config} at {t}: {new_cell['leaks']} forbidden retrievals")
            for metric in (*HIGHER_IS_BETTER, *LOWER_IS_BETTER, *REPORT_ONLY):
                b, n = base_cell.get(metric), new_cell.get(metric)
                regression = False
                if gated and b is not None and n is not None:
                    if metric in HIGHER_IS_BETTER:
                        regression = n < b - tolerance
                    elif metric in LOWER_IS_BETTER:
                        regression = n > b + tolerance
                out.deltas.append(Delta(config, t, metric, b, n, gated, regression))
    return out


def render(result: Comparison, tolerance: float) -> str:
    lines = ["# Benchmark comparison", ""]
    if result.incompatible:
        lines.append("**Refused: the runs are not comparable.**")
        lines += [f"- {reason}" for reason in result.incompatible]
        return "\n".join(lines) + "\n"
    verdict = "REGRESSION" if result.exit_code else "no regression"
    lines += [f"**Result: {verdict}** (tolerance {tolerance})", ""]
    if result.leaks:
        lines += ["Security failures (hard, not averaged):"]
        lines += [f"- {leak}" for leak in result.leaks]
        lines.append("")
    lines += [
        "| config | threshold | metric | baseline | new | change | |",
        "|---|---|---|---|---|---|---|",
    ]

    def fmt(v: float | None) -> str:
        return "n/a" if v is None else f"{v:.3f}"

    for d in result.deltas:
        if not d.gated and d.change in (None, 0.0):
            continue
        change = "n/a" if d.change is None else f"{d.change:+.3f}"
        flag = "REGRESSION" if d.regression else ("" if d.gated else "info")
        lines.append(
            f"| {d.config} | {d.threshold} | {d.metric} | {fmt(d.baseline)} | {fmt(d.new)} "
            f"| {change} | {flag} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diff a benchmark run against a baseline.")
    parser.add_argument("baseline", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--tolerance", type=float, default=0.02)
    parser.add_argument("--threshold", default=None, help="gate this threshold, e.g. 0.30")
    parser.add_argument("--gate-all", action="store_true")
    args = parser.parse_args(argv)
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    new = json.loads(args.new.read_text(encoding="utf-8"))
    result = compare(
        baseline, new, tolerance=args.tolerance, threshold=args.threshold, gate_all=args.gate_all
    )
    sys.stdout.write(render(result, args.tolerance))
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
