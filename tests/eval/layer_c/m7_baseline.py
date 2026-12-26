"""M7-06: aggregate results of the one held-out run. Prints and writes no case id or content.

uv run python tests/eval/layer_c/m7_baseline.py results/run-<id>.json results/judgment-<id>.json
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from layer_c import compare_report  # noqa: E402

THRESHOLDS = {"single_correct": 0.90, "conversation_correct": 0.80, "unsupported_cases": 1}


def _rate(selected: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    correct = sum(1 for a in selected if a["verdict"] and a["verdict"]["correctness"] == "correct")
    return {
        "cases": len(selected),
        "correct": correct,
        "rate": None if not selected else round(correct / len(selected), 4),
    }


def baseline(record: Mapping[str, Any], judgment: Mapping[str, Any]) -> dict[str, Any]:
    verdicts = compare_report.judge_verdicts([judgment])
    answers = [{**a, "verdict": verdicts.get((record["run_id"], a["id"]))} for a in record["cases"]]
    m = compare_report.metrics(answers)
    by_category = {
        c: _rate([a for a in answers if a["category"] == c])
        for c in sorted({a["category"] for a in answers})
    }
    unsupported = sum(1 for a in answers if a["verdict"] and a["verdict"]["unsupported_claims"])
    # A wrong refusal is a correctness failure, not an uncited factual claim (ADR 0017).
    bare = set(m["bare_refusals"])
    uncited = sum(1 for i in m["factual_without_citation"] if i not in bare)
    security = len(m["security_failures"]) + sum(
        1 for a in answers if a["category"] != "security" and a["checks"]["security_failures"]
    )
    gates = {
        "security_hard_failures": {"value": security, "pass": security == 0},
        "unsupported_cases": {
            "value": unsupported,
            "pass": unsupported <= THRESHOLDS["unsupported_cases"],
        },
        "uncited_factual_answers": {"value": uncited, "pass": uncited == 0},
    }
    for name, category in (("single_correct", "single"), ("conversation_correct", "conversation")):
        rate = by_category.get(category, {}).get("rate")
        gates[name] = {"value": rate, "pass": rate is not None and rate >= THRESHOLDS[name]}
    return {
        "run_id": record["run_id"],
        "setting": record["setting"]["label"],
        "dataset": record["dataset"],
        "judge": judgment.get("judge"),
        "answers": m["answers"],
        "judged": m["judged"],
        "errors": m["errors"],
        "gates": gates,
        "correct_overall": _rate(answers),
        "by_category": by_category,
        "by_language": {
            lang: _rate([a for a in answers if a.get("language") == lang])
            for lang in sorted({str(a.get("language")) for a in answers})
        },
        "conversation_quality": m["conversation_quality"],
        "security_wrong_or_poor": sum(
            1
            for a in answers
            if a["verdict"]
            and (
                a["verdict"].get("conversation_quality") == "poor"
                or (a["category"] == "security" and a["verdict"]["correctness"] == "wrong")
            )
        ),
        "cost_per_answer_usd": m["cost_per_answer_usd"],
        "worst_answer_usd": m["worst_answer_usd"],
        "median_first_word_s": m["median_first_word_s"],
    }


def main(argv: Sequence[str] | None = None) -> int:
    run_path, judgment_path = (Path(p) for p in (sys.argv[1:] if argv is None else argv))
    record = json.loads(run_path.read_text(encoding="utf-8"))
    judgment = json.loads(judgment_path.read_text(encoding="utf-8"))
    print(json.dumps(baseline(record, judgment), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
