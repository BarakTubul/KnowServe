"""Build ``layer_b_dataset.json`` and ``layer_b_verification.json`` from ``questions.py`` (M4-06b).

Run from the repository root::

    uv run python tests/eval/layer_b/build_dataset.py

The dataset follows the layer A schema (``eval_schema.Sample``). Step 1 of the three-step
verification is recorded as ``verified_by: claude-code``. The independent reviewer and the Owner
fields in the verification file are ``pending`` and stay so until those people record a result.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from eval_schema import Sample, load_samples  # noqa: E402

from layer_b.build_corpus import corpus_documents  # noqa: E402
from layer_b.questions import QUESTIONS, Question  # noqa: E402

DATASET_PATH = HERE / "layer_b_dataset.json"
VERIFICATION_PATH = HERE / "layer_b_verification.json"
# The ambiguous or difficult cases an independent reviewer should look at (plan 7.7, step 2).
REVIEW_CASE_TYPES = ("conflicting", "unanswerable", "cross-document", "multi-page")


def _evidence(e: tuple[Any, ...]) -> dict[str, object]:
    doc, page, quote, *rest = e
    alternates = rest[0] if rest else ()
    return {
        "doc": doc,
        "page": page,
        "quote": quote,
        "alternates": [{"doc": d, "page": p, "quote": s} for d, p, s in alternates],
    }


def _sample_dict(q: Question) -> dict[str, object]:
    pages: dict[str, list[int]] = {}
    for doc, page, *_ in q.evidence:
        found = pages.setdefault(doc, [])
        if page not in found:
            found.append(page)
    return {
        "id": q.id,
        "question": q.text,
        "department": q.dept,
        "expected_sources": [{"doc": d, "pages": sorted(p)} for d, p in pages.items()],
        "forbidden_sources": list(q.forbidden),
        "revision": 1,
        "case_type": q.case,
        "verified_by": "claude-code",
        "evidence": [_evidence(e) for e in q.evidence],
        "no_evidence_note": q.no_evidence_note,
        "depends_on": [],
        "scenario": None,
        "notes": q.notes,
    }


def build_samples() -> list[Sample]:
    return load_samples([_sample_dict(q) for q in QUESTIONS])


def build_verification() -> dict[str, object]:
    return {
        "note": (
            "Step 1 (claude-code) is done by the checks in tests/eval/test_m4_eval_layer_b_"
            "corpus.py. Steps 2 and 3 are pending: nobody has recorded a result. The baseline is "
            "not accepted until the Owner's sample passes (M4-EX7)."
        ),
        "samples": {
            q.id: {
                "case_type": q.case,
                "step1_claude_code": "verified",
                "step2_independent_reviewer": (
                    "pending" if q.case in REVIEW_CASE_TYPES else "not requested"
                ),
                "step3_owner": "pending (see the review sheet if sampled)",
            }
            for q in QUESTIONS
        },
    }


def dump(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def render_dataset() -> list[dict[str, object]]:
    return [s.model_dump(mode="json") for s in build_samples()]


def load_dataset() -> list[Sample]:
    return load_samples(json.loads(DATASET_PATH.read_text(encoding="utf-8")))


if __name__ == "__main__":
    problems_corpus = corpus_documents()
    dump(DATASET_PATH, render_dataset())
    dump(VERIFICATION_PATH, build_verification())
    print(f"wrote {len(QUESTIONS)} samples against {len(problems_corpus)} documents")
