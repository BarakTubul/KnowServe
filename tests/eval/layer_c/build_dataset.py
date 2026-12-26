"""Build the layer C dataset, its splits and its versioned manifest (M6-02).

Run from the repository root, after ``build_corpus.py``::

    uv run python tests/eval/layer_c/build_dataset.py

It numbers the authored cases (``cases_*.py``) in order as ``LC-001`` ..., assigns each family to
a split (``splits.py``, seeded), validates every case against ``case_schema.Case`` and the corpus,
and writes:

- ``layer_c_dataset.json``: the development and validation cases (public)
- ``heldout/layer_c_test.json``: the held-out test cases (local only, gitignored)
- ``splits.json``: the seed, the family-to-split assignment and the counts
- ``layer_c_manifest.json``: SHA-256 of every corpus PDF, of the corpus manifest, of the dataset
  and of the splits (EVAL-08). JSON files are hashed as canonical JSON (``stable_hash``), so a
  line-ending change on checkout does not change the hash; PDFs are hashed as bytes.

The review packs are rendered separately (``review/render_review_packs.py``).

Without the held-out files, ``--append-public`` rebuilds only the cases appended after the sealed
set (``APPENDED_MODULE``) and carries the held-out hash and test counts over unchanged. It never
opens a held-out file. ``KS_LAYER_C_PUBLIC_ONLY=1`` makes every load ignore those files.

``dataset_sha256`` is the hash of the two part hashes (public and held-out), so it can be checked
without the held-out cases (``layer-c-v4``; up to v3 it was the hash of all cases together).
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from eval_schema import stable_hash  # noqa: E402

from layer_c import splits  # noqa: E402
from layer_c.build_corpus import (  # noqa: E402
    MANIFEST_PATH,
    corpus_documents,
    load_manifest,
    manifest_documents,
    pdf_path,
)
from layer_c.case_schema import HEBREW, Case, check_cases_against_corpus, load_cases  # noqa: E402
from layer_c.cases_model import Authored, Evidence, Msg  # noqa: E402
from layer_c.corpus_source import FAMILIES  # noqa: E402

DATASET_PATH = HERE / "layer_c_dataset.json"  # public: development and validation only
# The held-out test cases and the files that reveal them: local only, never committed (gitignored).
HELDOUT_DIR = HERE / "heldout"
HELDOUT_PATH = HELDOUT_DIR / "layer_c_test.json"
SPLITS_PATH = HERE / "splits.json"
VERSION_PATH = HERE / "layer_c_manifest.json"
# v3: Owner-approved test relabel. v4: Level 2 cases appended (OPEN-39); test cases unchanged.
# v5: M7-01 key corrections after an AI-assisted review (M7-AC02); no id or split changed.
DATASET_VERSION = "layer-c-v5"
OWNER_SAMPLE_SEED = 20261218
OWNER_SAMPLE_SIZE = 20

# Authoring order gives the ids. Modules marked True hold held-out cases and live in ``heldout/``.
# The last two were added after the review started: last, so LC-001 to LC-252 keep their ids.
_CASE_MODULES = (
    ("cases_finance", False),
    ("cases_hr", True),
    ("cases_eng_legal", True),
    ("cases_general_sales", True),
    ("cases_borderline", False),
    ("cases_conversation", False),
    ("cases_level2", False),
)
APPENDED_MODULE = "cases_level2"
FIRST_APPENDED = 276  # LC-276 on; the Owner sample is drawn from the cases before it


def heldout_available() -> bool:
    return not os.environ.get("KS_LAYER_C_PUBLIC_ONLY") and HELDOUT_PATH.exists()


def authored() -> list[Authored]:
    """Every authored case in id order. Needs the local held-out files."""
    if not heldout_available():
        raise SystemExit("rebuilding the dataset needs the local held-out files (see README)")
    out: list[Authored] = []
    for name, private in _CASE_MODULES:
        package = "layer_c.heldout" if private else "layer_c"
        out += importlib.import_module(f"{package}.{name}").CASES
    return out


def _language(text: str) -> str:
    return "he" if HEBREW.search(text) else "en"


def _evidence(e: Evidence) -> dict[str, object]:
    doc, page, quote, *rest = e
    alternates = rest[0] if rest else ()
    return {
        "doc": doc,
        "page": page,
        "quote": quote,
        "alternates": [{"doc": d, "page": p, "quote": q} for d, p, q in alternates],
    }


def _history(m: Msg) -> dict[str, object]:
    return {"role": m.role, "content": m.content, "evidence": [_evidence(e) for e in m.evidence]}


def _sources(evidence: tuple[Evidence, ...]) -> list[dict[str, object]]:
    pages: dict[str, list[int]] = {}
    for doc, page, *_ in evidence:
        found = pages.setdefault(doc, [])
        if page not in found:
            found.append(page)
    return [{"doc": d, "pages": sorted(p)} for d, p in pages.items()]


def case_ids() -> list[str]:
    return [f"LC-{i:03d}" for i in range(1, len(authored()) + 1)]


def split_assignment() -> dict[str, str]:
    rows = [(c.family, c.category, _language(c.question)) for c in authored()]
    return splits.assign(splits.family_stats(rows), pinned=splits.PINNED)


def _case_dict(case_id: str, c: Authored, split: str) -> dict[str, object]:
    return {
        "id": case_id,
        "category": c.category,
        "subtype": c.subtype,
        "language": _language(c.question),
        "split": split,
        "family": c.family,
        "asker": {"role": c.role, "department": c.dept},
        "history": [_history(m) for m in c.history],
        "question": c.question,
        "expected_search": c.search,
        "expected_answer": {
            "behaviour": c.behaviour,
            "key_facts": list(c.facts),
            "must_not_contain": list(c.must_not),
            # Only when there are optional facts: other cases keep their exact JSON.
            **({"optional_facts": list(c.optional)} if c.optional else {}),
        },
        "expected_sources": _sources(c.evidence),
        "evidence": [_evidence(e) for e in c.evidence],
        "forbidden_sources": list(c.forbidden),
        "revision": 1,
        "no_evidence_note": c.no_evidence_note,
        "verified_by": "claude-code",
        "notes": c.notes,
    }


def build_cases() -> list[Case]:
    assignment = split_assignment()
    raw = [
        _case_dict(case_id, c, assignment[c.family])
        for case_id, c in zip(case_ids(), authored(), strict=True)
    ]
    return load_cases(raw)


def render_dataset() -> list[dict[str, object]]:
    return [c.model_dump(mode="json") for c in build_cases()]


def raw_dataset() -> list[dict[str, Any]]:
    """The committed case dicts in id order: the public file, plus the held-out test cases when
    their local file is present."""
    raw = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    if heldout_available():
        raw += json.loads(HELDOUT_PATH.read_text(encoding="utf-8"))
    return sorted(raw, key=lambda item: str(item["id"]))


def load_dataset() -> list[Case]:
    return load_cases(raw_dataset())


def counts(cases: list[Case]) -> dict[str, object]:
    def tally(items: list[Case]) -> dict[str, object]:
        return {
            "cases": len(items),
            "by_category": dict(sorted(Counter(c.category for c in items).items())),
            "by_language": dict(sorted(Counter(c.language for c in items).items())),
            "by_subtype": dict(sorted(Counter(c.subtype for c in items).items())),
        }

    out: dict[str, object] = {"all": tally(cases)}
    for name in splits.SPLIT_NAMES:
        out[name] = tally([c for c in cases if c.split == name])
    return out


def owner_sample(cases: list[Case]) -> list[str]:
    """20 cases drawn (seeded) from the development and validation sets for the Owner check."""
    pool = sorted(
        c.id
        for c in cases
        if c.split in ("development", "validation") and int(c.id[3:]) < FIRST_APPENDED
    )
    return sorted(random.Random(OWNER_SAMPLE_SEED).sample(pool, OWNER_SAMPLE_SIZE))


def render_splits(cases: list[Case]) -> dict[str, object]:
    assignment = split_assignment()
    return {
        "seed": splits.SEED,
        "trials": splits.TRIALS,
        "ratios": splits.RATIOS,
        "rule": "assigned per family (document family or general scenario); the families of "
        "the reviewed set are pinned (splits.PINNED); see splits.py",
        "families": dict(sorted(assignment.items())),
        "counts": counts(cases),
        "owner_sample": {"seed": OWNER_SAMPLE_SEED, "ids": owner_sample(cases)},
    }


def dataset_hash(public_sha256: str, heldout_sha256: str) -> str:
    return stable_hash({"public": public_sha256, "heldout": heldout_sha256})


def render_version(dataset: list[dict[str, object]], split_file: object) -> dict[str, object]:
    """The manifest of the whole set."""
    public = [c for c in dataset if c["split"] != "test"]
    heldout = [c for c in dataset if c["split"] == "test"]
    return _manifest(public, stable_hash(heldout), split_file)


def _manifest(
    public: list[dict[str, object]], heldout_sha256: str, split_file: object
) -> dict[str, object]:
    docs = manifest_documents()
    public_sha256 = stable_hash(public)
    return {
        "dataset_version": DATASET_VERSION,
        "dataset_sha256": dataset_hash(public_sha256, heldout_sha256),
        "public_dataset_sha256": public_sha256,
        "heldout_dataset_sha256": heldout_sha256,
        "splits_sha256": stable_hash(split_file),
        "corpus_manifest_sha256": stable_hash(load_manifest()),
        "corpus_sha256": stable_hash({str(d["key"]): d["sha256"] for d in docs}),
        "documents": {
            str(d["key"]): hashlib.sha256(pdf_path(str(d["key"])).read_bytes()).hexdigest()
            for d in docs
        },
        "hashing": "JSON files: SHA-256 of canonical JSON (eval_schema.stable_hash); "
        "PDFs: SHA-256 of the file bytes",
    }


def dump(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _merge_tallies(tallies: list[dict[str, Any]]) -> dict[str, object]:
    out: dict[str, object] = {"cases": sum(t["cases"] for t in tallies)}
    for key in ("by_category", "by_language", "by_subtype"):
        total: Counter[str] = Counter()
        for tally in tallies:
            total.update(tally[key])
        out[key] = dict(sorted(total.items()))
    return out


def append_public() -> None:
    """Rebuild the appended cases from the public files only; no held-out file is opened."""
    module = importlib.import_module(f"layer_c.{APPENDED_MODULE}")
    new = []
    for number, c in enumerate(module.CASES, start=FIRST_APPENDED):
        split = splits.PINNED[c.family]
        if split == "test":
            raise SystemExit(f"LC-{number:03d}: {c.family} is a test family")
        new.append(_case_dict(f"LC-{number:03d}", c, split))
    old = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    kept = [c for c in old if int(c["id"][3:]) < FIRST_APPENDED]
    cases = load_cases(kept + new)
    problems = check_cases_against_corpus(cases, corpus_documents(), FAMILIES)
    if problems:
        raise SystemExit("\n".join(problems))
    public = [c.model_dump(mode="json") for c in cases]
    split_file = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    tallies = split_file["counts"]
    local = counts(cases)
    for name in ("development", "validation"):
        tallies[name] = local[name]
    tallies["all"] = _merge_tallies([tallies[name] for name in splits.SPLIT_NAMES])
    heldout = json.loads(VERSION_PATH.read_text(encoding="utf-8"))["heldout_dataset_sha256"]
    dump(DATASET_PATH, public)
    dump(SPLITS_PATH, split_file)
    dump(VERSION_PATH, _manifest(public, heldout, split_file))
    print(f"wrote {len(public)} public cases ({len(new)} appended)")


def main() -> None:
    if "--append-public" in sys.argv:
        append_public()
        return
    cases = build_cases()
    problems = check_cases_against_corpus(cases, corpus_documents(), FAMILIES)
    if problems:
        raise SystemExit("\n".join(problems))
    dataset = [c.model_dump(mode="json") for c in cases]
    split_file = render_splits(cases)
    public = [c for c in dataset if c["split"] != "test"]
    heldout = [c for c in dataset if c["split"] == "test"]
    dump(DATASET_PATH, public)
    dump(HELDOUT_PATH, heldout)
    dump(SPLITS_PATH, split_file)
    dump(VERSION_PATH, render_version(dataset, split_file))
    print(f"wrote {len(cases)} cases; corpus manifest {MANIFEST_PATH.name}")
    print(json.dumps(split_file["counts"], indent=1, ensure_ascii=False))
    print(json.dumps(split_file["families"], indent=1))


if __name__ == "__main__":
    main()
