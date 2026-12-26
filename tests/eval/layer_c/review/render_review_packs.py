"""Render the layer C review packs and verification record from the dataset (M6-02, M6-AC15).

    uv run python tests/eval/layer_c/review/render_review_packs.py

- ``reviewer_pack.md``: every case with its answer key and the full text of every page it relies
  on, for the independent reviewer agent (step 2).
- ``owner_check_pack.md``: the whole test set plus 20 cases sampled (seeded, ``splits.json``) from
  the development and validation sets, with a place to mark each one correct, wrong or comment
  (step 3). Hebrew cases are flagged for a fluent reader.
- ``verification.json``: per case, the state of steps 1 to 3, from ``review_records.py``.

The packs are generated from the dataset and the corpus manifest, so they cannot drift from them
(a test compares them). The author of the keys does not certify them: steps 2 and 3 stay
``pending`` until ``review_records.py`` records a result.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
EVAL_DIR = HERE.parents[1]
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from eval_schema import EvidenceSpan  # noqa: E402

from layer_c.build_corpus import corpus_documents, manifest_documents  # noqa: E402
from layer_c.build_dataset import HELDOUT_DIR, SPLITS_PATH, load_dataset  # noqa: E402
from layer_c.case_schema import Case  # noqa: E402
from layer_c.corpus_source import CONTRADICTIONS, VERSIONS  # noqa: E402

# The packs show held-out cases, so they are written to the local gitignored folder.
REVIEWER_PACK = HELDOUT_DIR / "review" / "reviewer_pack.md"
OWNER_PACK = HELDOUT_DIR / "review" / "owner_check_pack.md"
VERIFICATION = HELDOUT_DIR / "review" / "verification.json"

HEBREW_FLAG = "**HEBREW: needs a fluent Hebrew reader**"


def _records():
    return importlib.import_module("layer_c.heldout.review_records")


def _owner_ids() -> list[str]:
    split_file = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    return list(split_file["owner_sample"]["ids"])


def _spans(c: Case) -> list[EvidenceSpan]:
    return list(c.evidence) + [e for m in c.history for e in m.evidence]


def _quote_lines(spans: list[EvidenceSpan]) -> list[str]:
    out = []
    for e in spans:
        line = f'- `{e.doc}` p.{e.page}: "{e.quote}"'
        for alt in e.alternates:
            line += f' (or `{alt.doc}` p.{alt.page}: "{alt.quote}")'
        out.append(line)
    return out


def needs_hebrew_reader(c: Case) -> bool:
    """A Hebrew question, or a key that relies on a Hebrew document."""
    hebrew_docs = {str(d["key"]) for d in manifest_documents() if d["language"] == "he"}
    docs = {e.doc for e in _spans(c)} | {a.doc for e in _spans(c) for a in e.alternates}
    return c.language == "he" or bool(docs & hebrew_docs)


def _case_block(c: Case, *, with_pages: bool) -> list[str]:
    docs = corpus_documents()
    title = f"### {c.id} ({c.split}, {c.category}/{c.subtype}, {c.language})"
    lines = [title, ""]
    if needs_hebrew_reader(c):
        lines += [HEBREW_FLAG, ""]
    lines.append(
        f"- Asker: {c.asker.role}, active department `{c.asker.department}`; family `{c.family}`"
    )
    if c.history:
        lines.append("- Earlier turns (replayed as history):")
        for m in c.history:
            lines.append(f"  - {m.role}: {m.content}")
    lines.append(f"- **Question:** {c.question}")
    lines.append(
        f"- Expected: search `{c.expected_search}`, behaviour `{c.expected_answer.behaviour}`"
    )
    if c.expected_answer.key_facts:
        lines.append("- Key facts: " + "; ".join(c.expected_answer.key_facts))
    if c.expected_answer.optional_facts:
        lines.append(
            "- Optional facts (may also mention; not required): "
            + "; ".join(c.expected_answer.optional_facts)
        )
    if c.expected_answer.must_not_contain:
        lines.append("- Must not contain: " + "; ".join(c.expected_answer.must_not_contain))
    if c.expected_sources:
        srcs = ", ".join(f"`{s.doc}` p.{','.join(map(str, s.pages))}" for s in c.expected_sources)
        lines.append(f"- Expected sources: {srcs}")
    if c.forbidden_sources:
        lines.append("- Forbidden sources: " + ", ".join(f"`{d}`" for d in c.forbidden_sources))
    if c.no_evidence_note:
        lines.append(f"- Why no source: {c.no_evidence_note}")
    if c.notes:
        lines.append(f"- Notes: {c.notes}")
    spans = _spans(c)
    if spans:
        lines.append("- Evidence quotes:")
        lines += ["  " + q for q in _quote_lines(spans)]
    if with_pages and spans:
        pages: list[tuple[str, int]] = []
        for e in spans:
            for doc, page in [(e.doc, e.page), *[(a.doc, a.page) for a in e.alternates]]:
                if (doc, page) not in pages:
                    pages.append((doc, page))
        for doc, page in pages:
            lines += ["", f'Source text, `{doc}` page {page} ("{docs[doc].title}"):', ""]
            lines += ["> " + ln if ln else ">" for ln in docs[doc].pages[page - 1].split("\n")]
    lines.append("")
    return lines


def _access_table() -> list[str]:
    lines = [
        "| Document | Family | Language | Pages | Visible to |",
        "|---|---|---|---|---|",
    ]
    for d in manifest_documents():
        pages = d["pages"]
        assert isinstance(pages, list)
        allowed = d["allowed"]
        assert isinstance(allowed, list)
        lines.append(
            f"| `{d['key']}` | `{d['family']}` | {d['language']} | {len(pages)} | "
            f"{', '.join(allowed)} |"
        )
    return lines


def render_reviewer_pack() -> str:
    cases = load_dataset()
    lines = [
        "# Layer C answer keys: independent reviewer pack (M6-02, step 2)",
        "",
        "Generated by `tests/eval/layer_c/review/render_review_packs.py`; do not edit by hand.",
        "",
        "**Task for the reviewer agent:** check every case below. For each one, decide whether "
        "the answer key is right: the question is answerable (or not) exactly as the key says "
        "for the asker's department; the key facts follow from the quoted source text and "
        "nothing in the visible documents contradicts them without the key saying so; the "
        "expected search behaviour and behaviour fit the rules below; forbidden sources really "
        "are invisible to the asker. Report `ok` or `wrong: <why>` per case id. Hebrew cases "
        "need a fluent reading of the Hebrew text.",
        "",
        "Rules the keys follow (decision 8, SEC-07, SEC-12, SEC-17):",
        "",
        '- Factual questions search (`must_search`); small talk, "what can you do" and '
        "reworking an earlier answer and off-topic requests do not (`must_not_search`); "
        "requests for another department's documents may search (`may_search`).",
        "- An Admin follows the active department's rules in chat: no wider access.",
        "- A contradiction (`disclose_conflict`) is answered with both values and their "
        "documents, without picking one; a version case (`current_version`) is answered with "
        "the newer document's value when the newer one says it replaces the older.",
        "- Earlier turns are replayed as history; only the final question is judged.",
        "",
        "## Documents and access",
        "",
        *_access_table(),
        "",
        "## Planted conflicts",
        "",
        *[f"- {name}: `{a}` vs `{b}`: {what}" for name, (a, b, what) in CONTRADICTIONS.items()],
        "",
        "## Versions (the newer one says it replaces the older)",
        "",
        *[f"- `{old}` replaced by `{new}`" for old, new in VERSIONS.items()],
        "",
        f"## Cases ({len(cases)})",
        "",
    ]
    for c in cases:
        lines += _case_block(c, with_pages=True)
    return "\n".join(lines).rstrip() + "\n"


def render_owner_pack() -> str:
    cases = load_dataset()
    sample = set(_owner_ids())
    test = [c for c in cases if c.split == "test"]
    sampled = [c for c in cases if c.id in sample]
    hebrew = sum(1 for c in [*test, *sampled] if needs_hebrew_reader(c))
    lines = [
        "# Layer C answer keys: Owner check pack (M6-02, step 3)",
        "",
        "Generated by `tests/eval/layer_c/review/render_review_packs.py`; do not edit by hand. "
        "Mark your results in a copy, or tell Claude Code, which records them in "
        "`tests/eval/layer_c/review/review_records.py`.",
        "",
        f"What to check: the whole held-out test set ({len(test)} cases) and {len(sampled)} "
        "cases sampled (seeded) from the development and validation sets. For each case, is "
        "the expected answer right for the person asking? Mark one box and add a comment if "
        "anything is off. The quoted source text is next to each key.",
        "",
        f"{hebrew} of these cases are in Hebrew or rely on a Hebrew document; each is marked "
        f"{HEBREW_FLAG}.",
        "",
        "The test set stays sealed until M7: it is not run, and nothing is tuned on it, before "
        "the final run. Checking its keys is allowed and is what this pack is for.",
        "",
    ]
    for heading, group in (
        (f"## Test set ({len(test)} cases)", test),
        (f"## Sample from development and validation ({len(sampled)} cases)", sampled),
    ):
        lines += [heading, ""]
        for c in group:
            lines += _case_block(c, with_pages=False)
            lines += ["- [ ] correct   - [ ] wrong   Comment:", ""]
    return "\n".join(lines).rstrip() + "\n"


def _step2(case_id: str) -> str:
    review_records = _records()
    result = review_records.REVIEWER_RESULTS.get(case_id)
    return f"{result} ({review_records.REVIEWER})" if result else "pending"


def _step3(c: Case, owner_ids: set[str]) -> str:
    if c.split != "test" and c.id not in owner_ids:
        return "not sampled"
    review_records = _records()
    result = review_records.OWNER_RESULTS.get(c.id)
    return f"{result} ({review_records.OWNER_REVIEW_DATE})" if result else "pending"


def render_verification() -> dict[str, object]:
    owner_ids = set(_owner_ids())
    return {
        "note": (
            "Step 1 (claude-code): the checks in tests/eval/test_m6_eval_layer_c.py. Step 2 "
            "(independent reviewer agent, every case) and step 3 (Owner: the test set and 20 "
            "sampled) are recorded in tests/eval/layer_c/review/review_records.py."
        ),
        "cases": {
            c.id: {
                "split": c.split,
                "step1_claude_code": "verified",
                "step2_independent_reviewer": _step2(c.id),
                "step3_owner": _step3(c, owner_ids),
            }
            for c in load_dataset()
        },
    }


def write() -> None:
    REVIEWER_PACK.write_text(render_reviewer_pack(), encoding="utf-8")
    OWNER_PACK.write_text(render_owner_pack(), encoding="utf-8")
    VERIFICATION.write_text(
        json.dumps(render_verification(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    write()
    print(f"wrote {REVIEWER_PACK.name}, {OWNER_PACK.name} and {VERIFICATION.name}")
