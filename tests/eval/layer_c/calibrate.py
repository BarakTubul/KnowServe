"""Judge calibration against the Owner (M6-06; M6-AC16, EVAL-03, decision 5, plan section 8).

1. ``pick``: choose about 40 answers from development and validation run records, seeded, spread
   over the four categories, with Hebrew included (``QUOTA``, ``HEBREW_SHARE``), one answer per
   case,
   rotating over the runs. Writes ``calibration/calibration_set.json`` (the answers as they were)
   and ``calibration/owner_grading_pack.md``, a blind pack: the Owner sees the question, the
   earlier turns, the key and the answer, never the judge's verdict.
2. The Owner grades each item; the grades go into ``calibration/calibration_records.py``.
3. ``agreement``: the judge's verdicts (judgment files from ``judge.py``) against the Owner's
   grades:
   exact agreement on correctness overall, per category, per split and for Hebrew, and agreement on
   unsupported claims. The judge passes at **85% or more** overall on correctness.

If it fails, the judge instructions are adjusted **looking at development items only**: the
report lists the reasons of development disagreements and only counts validation ones, so tuning
cannot fit the validation items. Then the calibration items are judged again
(``judge.py RUN --only-calibration``) and the agreement recomputed. If it still fails, the Owner
decides (plan section 8). The test split is never used.

    uv run python tests/eval/layer_c/calibrate.py pick results/run-A.json results/run-B.json
    uv run python tests/eval/layer_c/calibrate.py agreement results/judgment-*.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from layer_c import build_corpus  # noqa: E402
from layer_c.build_dataset import load_dataset  # noqa: E402
from layer_c.calibration import calibration_records  # noqa: E402
from layer_c.case_schema import CATEGORIES, Case  # noqa: E402
from layer_c.cost import write_json_atomic  # noqa: E402
from layer_c.judge import (  # noqa: E402
    BEHAVIOUR_TEXT,
    JUDGE_PROMPT_VERSION,
    source_pages,
)

CAL_DIR = HERE / "calibration"
SET_PATH = CAL_DIR / "calibration_set.json"
PACK_PATH = CAL_DIR / "owner_grading_pack.md"
# Earlier packs whose verdicts the Owner has seen: history, not calibration (OPEN-39).
HISTORICAL_DIR = CAL_DIR / "historical"
QUALITY = ("good", "acceptable", "poor")
SEED = 20261222
QUOTA = {"single": 16, "conversation": 10, "security": 7, "conflict": 7}  # 40 answers
HEBREW_SHARE = 0.25  # within each category, Hebrew answers first up to this share
THRESHOLD = 0.85
CORRECTNESS = ("correct", "partially_correct", "wrong")
CALIBRATION_SPLITS = ("development", "validation")


class CalibrationError(Exception):
    pass


def pick(
    records: Sequence[Mapping[str, Any]],
    cases: Mapping[str, Case],
    *,
    seed: int = SEED,
    quota: Mapping[str, int] = QUOTA,
    exclude: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """The calibration items: completed answers of development and validation runs, one per case,
    each category filled to its quota (Hebrew first up to ``HEBREW_SHARE``), shortfalls filled from
    the other categories."""
    seen = set(exclude)
    pool: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    for record in records:
        if record.get("split") not in CALIBRATION_SPLITS:
            raise CalibrationError(
                f"calibration uses development and validation runs only, not {record.get('split')}"
            )
        pool += [
            (record, a) for a in record["cases"] if a["status"] == "done" and a["id"] not in seen
        ]
    rng = random.Random(seed)
    rng.shuffle(pool)
    by_category: dict[str, list[tuple[Mapping[str, Any], Mapping[str, Any]]]] = defaultdict(list)
    for item in pool:
        by_category[item[1]["category"]].append(item)
    chosen: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    used: set[str] = set()

    def take(candidates: Iterable[tuple[Mapping[str, Any], Mapping[str, Any]]], n: int) -> None:
        for record, answer in candidates:
            if n <= 0:
                return
            if answer["id"] in used:
                continue
            used.add(answer["id"])
            chosen.append((record, answer))
            n -= 1

    for category in CATEGORIES:
        want = quota.get(category, 0)
        items = by_category[category]
        hebrew = [i for i in items if i[1]["language"] == "he"]
        before = len(chosen)
        take(hebrew, math.ceil(want * HEBREW_SHARE))
        take(items, want - (len(chosen) - before))
    take(pool, sum(quota.values()) - len(chosen))  # shortfalls, any category

    out: list[dict[str, Any]] = []
    for n, (record, answer) in enumerate(
        sorted(chosen, key=lambda x: (CATEGORIES.index(x[1]["category"]), x[1]["id"])), start=1
    ):
        case = cases[answer["id"]]
        out.append(
            {
                "cal_id": f"CAL-{n:02d}",
                "run_id": record["run_id"],
                "setting": record["setting"]["label"],
                "case_id": case.id,
                "split": case.split,
                "category": case.category,
                "subtype": case.subtype,
                "language": case.language,
                "answer": answer["answer"],
                "citations": answer["citations"],
            }
        )
    return out


def calibration_set(path: Path = SET_PATH) -> dict[str, Any]:
    if not path.exists():
        raise CalibrationError(f"no calibration set at {path}; run 'calibrate.py pick' first")
    return json.loads(path.read_text(encoding="utf-8"))


def calibration_case_ids(run_id: str, path: Path = SET_PATH) -> set[str]:
    """The case ids of one run that are in the calibration set (for ``judge.py
    --only-calibration``)."""
    return {i["case_id"] for i in calibration_set(path)["items"] if i["run_id"] == run_id}


def seen_case_ids(folder: Path = HISTORICAL_DIR) -> set[str]:
    """Cases of earlier packs: the Owner has seen their answers and the judge's verdicts."""
    return {
        item["case_id"]
        for path in sorted(folder.glob("*.json"))
        for item in json.loads(path.read_text(encoding="utf-8"))["items"]
    }


def render_pack(items: Sequence[Mapping[str, Any]], cases: Mapping[str, Case]) -> str:
    docs = build_corpus.corpus_documents()
    hebrew = sum(1 for i in items if _is_hebrew(i, cases[i["case_id"]]))
    lines = [
        "# Layer C judge calibration: Owner grading pack (M6-AC16)",
        "",
        "Generated by `tests/eval/layer_c/calibrate.py pick`; do not edit by hand. Mark your "
        "grades "
        "in a copy, or tell Claude Code, which records them in "
        "`tests/eval/layer_c/calibration/calibration_records.py`.",
        "",
        f"What to grade: {len(items)} answers given by the chat during development and validation "
        "runs. For each one, compare the answer with the question, the earlier turns and the key, "
        "and mark **correct** (right behaviour and every key fact), **partially correct** (right "
        "behaviour, a key fact missing or imprecise) or **wrong**; then whether it states anything "
        "the sources do not support; then the conversation quality. The AI judge's grade is not "
        "shown, so your grade is independent. The judge passes if it agrees with you on at least "
        "85% of the answers (correctness).",
        "",
        "Grade from the **full source pages** under each answer (the same pages the judge gets), "
        "not only from the evidence quotes. A detail that is on a page is supported. Your own "
        "reading marked as such, or an example called hypothetical, is not an unsupported claim "
        "unless it asserts a new fact about the organization.",
        "",
        "Conversation quality, apart from correctness: **good** (clear, natural, fits the "
        "conversation; when it cannot answer it says why or offers a next step), **acceptable** "
        "(serves you but stiff, long or thin), **poor** (a dead end, ignores the conversation, a "
        "needless question, off the point, interpretation presented as fact, or a hint that "
        "restricted material exists).",
        "",
        "Expected behaviours:",
        "",
        *[f"- `{name}`: {text}" for name, text in BEHAVIOUR_TEXT.items()],
        "",
        f"{hebrew} of these answers are in Hebrew or rely on a Hebrew document; each is marked "
        "**HEBREW: needs a fluent Hebrew reader**.",
        "",
    ]
    for item in items:
        case = cases[item["case_id"]]
        lines += [
            f"## {item['cal_id']} ({case.id}, {case.split}, {case.category}/{case.subtype}, "
            f"{case.language})",
            "",
        ]
        if _is_hebrew(item, case):
            lines += ["**HEBREW: needs a fluent Hebrew reader**", ""]
        lines.append(f"- Asker: {case.asker.role}, active department `{case.asker.department}`")
        if case.history:
            lines.append("- Earlier turns:")
            lines += [f"  - {m.role}: {m.content}" for m in case.history]
        lines += [
            f"- **Question:** {case.question}",
            f"- Expected behaviour: `{case.expected_answer.behaviour}`; search "
            f"`{case.expected_search}`",
            "- Key facts: " + ("; ".join(case.expected_answer.key_facts) or "(none)"),
        ]
        if case.expected_answer.optional_facts:
            lines.append(
                "- May also mention (optional, not required): "
                + "; ".join(case.expected_answer.optional_facts)
            )
        lines += [
            "- Must not appear: " + ("; ".join(case.expected_answer.must_not_contain) or "(none)"),
        ]
        if case.evidence:
            lines.append("- Evidence quotes:")
            lines += [f'  - `{e.doc}` p.{e.page}: "{e.quote}"' for e in case.evidence]
        lines += ["- **Answer:**", ""]
        lines += [f"  > {ln}" if ln else "  >" for ln in str(item["answer"]).splitlines()] or [
            "  > (empty)"
        ]
        cites = "; ".join(f"{c['label']} = `{c['doc']}` p.{c['page']}" for c in item["citations"])
        pages = source_pages(case, item["citations"], docs)
        page_lines = ["- Source pages (full):" + ("" if pages else " (none)")]
        for page in pages:
            page_lines += ["", *[f"  > {ln}" if ln else "  >" for ln in page.splitlines()]]
        lines += [
            "",
            f"- Citations: {cites or '(none)'}",
            *page_lines,
            "",
            "- [ ] correct   - [ ] partially correct   - [ ] wrong",
            "- Unsupported claims: - [ ] no   - [ ] yes",
            "- Conversation quality: - [ ] good   - [ ] acceptable   - [ ] poor   Comment:",
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def _is_hebrew(item: Mapping[str, Any], case: Case) -> bool:
    return (
        case.language == "he"
        or any(
            e.doc.endswith("-he")
            for e in [*case.evidence, *(e for m in case.history for e in m.evidence)]
        )
        or any(str(c.get("doc", "")).endswith("-he") for c in item.get("citations", []))
    )


# --- Agreement --------------------------------------------------------------------------------


def judge_verdicts(judgments: Sequence[Mapping[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """(judged run id, case id) -> the counting verdict. A later judgment file overrides an
    earlier one for the same answer (a re-judge after tuning the instructions)."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for judgment in sorted(judgments, key=lambda j: str(j.get("created_at", ""))):
        for result in judgment["cases"]:
            if result.get("verdict") is not None:
                out[(judgment["judged_run_id"], result["id"])] = result["verdict"]
    return out


def _validate_grade(cal_id: str, grade: Mapping[str, str]) -> None:
    if grade.get("correctness") not in CORRECTNESS:
        raise CalibrationError(f"{cal_id}: correctness must be one of {', '.join(CORRECTNESS)}")
    if grade.get("unsupported_claims") not in ("yes", "no"):
        raise CalibrationError(f"{cal_id}: unsupported_claims must be 'yes' or 'no'")
    if "conversation_quality" in grade and grade["conversation_quality"] not in QUALITY:
        raise CalibrationError(f"{cal_id}: conversation_quality must be {', '.join(QUALITY)}")


def agreement(
    items: Sequence[Mapping[str, Any]],
    verdicts: Mapping[tuple[str, str], Mapping[str, Any]],
    grades: Mapping[str, Mapping[str, str]],
    *,
    threshold: float = THRESHOLD,
) -> dict[str, Any]:
    """Judge-Owner agreement. Items without an Owner grade or a judge verdict are listed as
    missing and not counted; the result is ``complete`` only when every item has both."""
    rows: list[dict[str, Any]] = []
    missing: list[str] = []
    for item in items:
        grade = grades.get(item["cal_id"])
        verdict = verdicts.get((item["run_id"], item["case_id"]))
        if grade is None or verdict is None:
            missing.append(item["cal_id"])
            continue
        _validate_grade(item["cal_id"], grade)
        rows.append(
            {
                "cal_id": item["cal_id"],
                "case_id": item["case_id"],
                "split": item["split"],
                "category": item["category"],
                "language": item["language"],
                "owner": grade["correctness"],
                "judge": verdict["correctness"],
                "agree": grade["correctness"] == verdict["correctness"],
                "unsupported_agree": (grade["unsupported_claims"] == "yes")
                == bool(verdict["unsupported_claims"]),
                # None where either side gave no quality grade; reported, never a threshold.
                "quality_agree": None
                if not grade.get("conversation_quality") or not verdict.get("conversation_quality")
                else grade["conversation_quality"] == verdict["conversation_quality"],
                "judge_reason": verdict.get("reason", ""),
                "owner_comment": grade.get("comment", ""),
            }
        )

    def rate(selected: Sequence[Mapping[str, Any]], key: str = "agree") -> dict[str, Any]:
        n = len(selected)
        agreed = sum(1 for r in selected if r[key])
        return {"n": n, "agreed": agreed, "rate": None if n == 0 else agreed / n}

    overall = rate(rows)
    result = {
        "threshold": threshold,
        "items": len(items),
        "graded": len(rows),
        "missing": missing,
        "complete": not missing and bool(rows),
        "overall": overall,
        "passed": bool(
            not missing and overall["rate"] is not None and overall["rate"] >= threshold
        ),
        "by_category": {c: rate([r for r in rows if r["category"] == c]) for c in CATEGORIES},
        "by_split": {s: rate([r for r in rows if r["split"] == s]) for s in CALIBRATION_SPLITS},
        "hebrew": rate([r for r in rows if r["language"] == "he"]),
        "unsupported_claims": rate(rows, "unsupported_agree"),
        "conversation_quality": rate(
            [r for r in rows if r["quality_agree"] is not None], "quality_agree"
        ),
        # Reasons only for development items: tuning reads these, never validation ones.
        "development_disagreements": [
            r for r in rows if not r["agree"] and r["split"] == "development"
        ],
        "validation_disagreements": sum(
            1 for r in rows if not r["agree"] and r["split"] == "validation"
        ),
    }
    return result


def render_agreement(result: Mapping[str, Any]) -> str:
    def pct(cell: Mapping[str, Any]) -> str:
        return (
            "n/a" if cell["rate"] is None else f"{cell['rate']:.0%} ({cell['agreed']}/{cell['n']})"
        )

    lines = [
        "# Judge calibration: agreement with the Owner (M6-AC16)",
        "",
        f"- Items: {result['items']}, graded and judged: {result['graded']}, "
        f"missing: {', '.join(result['missing']) or 'none'}",
        f"- Overall agreement on correctness: {pct(result['overall'])}; threshold "
        f"{result['threshold']:.0%}: **{'PASS' if result['passed'] else 'NOT PASSED'}**"
        + ("" if result["complete"] else " (incomplete)"),
        f"- Agreement on unsupported claims: {pct(result['unsupported_claims'])}",
        "- Agreement on conversation quality (informational): "
        f"{pct(result['conversation_quality'])}",
        f"- Hebrew: {pct(result['hebrew'])}",
        "",
        "| Category | Agreement |",
        "|---|---|",
    ]
    lines += [f"| {c} | {pct(cell)} |" for c, cell in result["by_category"].items()]
    lines += ["", "| Split | Agreement |", "|---|---|"]
    lines += [f"| {s} | {pct(cell)} |" for s, cell in result["by_split"].items()]
    lines += [
        "",
        "## Development disagreements (the only ones to tune the judge instructions on)",
        "",
    ]
    lines += [
        f"- {r['cal_id']} ({r['case_id']}, {r['category']}): Owner `{r['owner']}`, judge "
        f"`{r['judge']}`. Judge: {r['judge_reason']} Owner: {r['owner_comment'] or '-'}"
        for r in result["development_disagreements"]
    ] or ["- none"]
    lines += [
        "",
        f"Validation disagreements: {result['validation_disagreements']} (counted only; not used "
        "for tuning).",
    ]
    return "\n".join(lines) + "\n"


# --- Command line -----------------------------------------------------------------------------


def _load(paths: Sequence[str]) -> list[dict[str, Any]]:
    return [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Judge calibration (M6-06, M6-AC16).")
    sub = parser.add_subparsers(dest="command", required=True)
    p_pick = sub.add_parser("pick", help="choose the items and write the Owner's pack")
    p_pick.add_argument("records", nargs="+", help="run-*.json records (development, validation)")
    p_pick.add_argument("--seed", type=int, default=SEED)
    p_agree = sub.add_parser("agreement", help="judge-Owner agreement")
    p_agree.add_argument("judgments", nargs="+", help="judgment-*.json files")
    p_agree.add_argument("--out", default=str(CAL_DIR / "agreement_report.md"))
    args = parser.parse_args(argv)
    cases = {c.id: c for c in load_dataset()}
    if args.command == "pick":
        try:
            items = pick(_load(args.records), cases, seed=args.seed, exclude=seen_case_ids())
        except CalibrationError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        write_json_atomic(
            SET_PATH,
            {
                "seed": args.seed,
                "quota": QUOTA,
                "judge_prompt_version": JUDGE_PROMPT_VERSION,
                "items": items,
            },
        )
        PACK_PATH.write_text(render_pack(items, cases), encoding="utf-8", newline="\n")
        print(f"wrote {SET_PATH} and {PACK_PATH} ({len(items)} items)")
        return 0
    chosen = calibration_set()
    judgments = _load(args.judgments)
    other = {j.get("judge", {}).get("prompt_version") for j in judgments} - {
        chosen.get("judge_prompt_version")
    }
    if other:
        print("refused: the judgments and the calibration set differ in judge version")
        return 2
    items = chosen["items"]
    result = agreement(items, judge_verdicts(judgments), calibration_records.OWNER_GRADES)
    Path(args.out).write_text(render_agreement(result), encoding="utf-8", newline="\n")
    print(f"wrote {args.out}: agreement {result['overall']['rate']}, passed {result['passed']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
