"""M4-06c (M4-AC31, M4-AC32, M4-AC33, EVAL-08): the benchmark runner and the comparison tool.

Runs with the fake embedders only: no provider, no network, no paid call. Numbers from these runs
are never a baseline; the real baseline needs the Owner's OpenAI key.

The verdict classes follow the M4 evaluation policy: ``hard_fail`` (forbidden-source retrieval),
``regression_review`` (a primary-metric decrease, no numeric cut-off) and ``diagnostic``.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from eval_schema import Sample, load_samples
from layer_b import compare as cmp
from layer_b import runner, scoring
from layer_b.build_dataset import load_dataset
from layer_b.lexical_fake import LexicalFakeEmbeddingProvider
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.embeddings import FakeEmbeddingProvider

Factory = async_sessionmaker[AsyncSession]
SLICE = ["fin-travel-2024", "fin-travel-2025", "hr-leave-policy", "legal-nda-template"]


def _sample(**over: Any) -> Sample:
    base: dict[str, Any] = {
        "id": "LB-01",
        "question": "a question",
        "department": "finance",
        "expected_sources": [{"doc": "d1", "pages": [1, 2]}],
        "forbidden_sources": [],
        "revision": 1,
        "case_type": "answerable",
        "verified_by": "claude-code",
        "evidence": [{"doc": "d1", "page": 1, "quote": "alpha beta"}],
        "no_evidence_note": "",
        "depends_on": [],
        "scenario": None,
        "notes": "",
    }
    base.update(over)
    return load_samples([base])[0]


def _hit(doc: str, page: int, sim: float, text: str = "") -> scoring.Hit:
    return scoring.Hit(doc, page, sim, text, max(1, len(text.split())))


# --- Pure scoring on hand-computed fixtures ---------------------------------------------------


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac31_scoring_matches_hand_computed_values() -> None:
    answerable = _sample()
    unanswerable = _sample(
        id="LB-02",
        case_type="unanswerable",
        expected_sources=[],
        evidence=[],
        no_evidence_note="nothing",
    )
    permission = _sample(
        id="LB-03",
        case_type="permission",
        expected_sources=[],
        evidence=[],
        forbidden_sources=["secret"],
        no_evidence_note="hidden",
    )
    retrieved = {
        "LB-01": [
            _hit("x", 1, 0.9),
            _hit("d1", 1, 0.8, "the alpha beta text"),
            _hit("d1", 1, 0.5, "more"),
            _hit("d1", 2, 0.25, "tail"),
        ],
        "LB-02": [_hit("x", 1, 0.4), _hit("x", 2, 0.2)],
        "LB-03": [_hit("secret", 1, 0.6)],
    }
    samples = [answerable, unanswerable, permission]
    at_30 = scoring.score(samples, retrieved, 0.30)
    # Retrieved at 0.30: x#1, d1#1, d1#1. Expected d1#1 and d1#2.
    assert at_30["recall_at_k"] == 0.5
    assert at_30["precision_at_k"] == pytest.approx(2 / 3)
    assert at_30["mrr"] == 0.5
    assert at_30["unanswerable_with_chunks"] == 1.0  # one chunk at 0.4
    assert at_30["duplicate_share"] == 1.0  # d1#1 twice
    assert at_30["context_coverage"] == 1.0  # "alpha beta" is in the context
    # Tokens per question: LB-01 has 1 + 4 + 1, LB-02 has 1 (0.4), LB-03 has 1.
    assert at_30["context_tokens_per_question"] == pytest.approx((6 + 1 + 1) / 3)
    assert at_30["leaks"] == 1
    # The leak is listed by question and source and classified hard_fail, not only counted.
    assert at_30["leak_details"] == [
        {
            "question": "LB-03",
            "department": "finance",
            "source": "secret",
            "page": 1,
            "similarity": 0.6,
            "classification": "hard_fail",
        }
    ]
    at_50 = scoring.score(samples, retrieved, 0.50)
    assert at_50["unanswerable_with_chunks"] == 0.0
    at_20 = scoring.score(samples, retrieved, 0.20)
    assert at_20["recall_at_k"] == 1.0  # d1#2 arrives at 0.25


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac31_default_sweep_covers_the_approved_ranges() -> None:
    assert scoring.DEFAULT_THRESHOLDS[0] == 0.15 and scoring.DEFAULT_THRESHOLDS[-1] == 0.50
    assert {0.20, 0.30, 0.45, 0.50} <= set(scoring.DEFAULT_THRESHOLDS)
    assert scoring.PROVISIONAL_THRESHOLD == 0.30


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac32_mixed_plan_holds_all_three_sizes() -> None:
    keys = [f"doc-{i}" for i in range(6)]
    plans = {p.name: p for p in runner.build_plans(keys)}
    assert set(plans) == {"uniform-256", "uniform-512", "uniform-768", "mixed"}
    assert set(plans["mixed"].sizes.values()) == {256, 512, 768}
    assert set(plans["uniform-512"].sizes.values()) == {512}
    assert runner.overlap_for(512) == 64


# --- Guards: no paid call, no unsafe database -------------------------------------------------


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac31_the_real_embedder_needs_a_flag_and_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KS_OPENAI_API_KEY", raising=False)
    with pytest.raises(SystemExit):
        runner.make_provider("openai", real_flag=True)  # no key
    monkeypatch.setenv("KS_OPENAI_API_KEY", "sk-test-not-real")
    with pytest.raises(SystemExit):
        runner.make_provider("openai", real_flag=False)  # key but no flag
    assert isinstance(runner.make_provider("fake", False), FakeEmbeddingProvider)


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://u:p@db.example.com:5432/knowserve_test",
        "postgresql+asyncpg://u:p@localhost:5433/knowserve",
    ],
)
def test_m4_ac31_the_runner_refuses_remote_or_unnamed_databases(url: str) -> None:
    with pytest.raises(SystemExit):
        runner.check_local_database(url)
    runner.check_local_database("postgresql+asyncpg://u:p@localhost:5433/knowserve_bench")


# --- End to end on a small slice (real extractor, chunker, retriever, PostgreSQL) -------------


@pytest.fixture
async def small_run(engine: AsyncEngine, session_factory: Factory) -> dict[str, Any]:
    return await runner.run_benchmark(
        session_factory,
        LexicalFakeEmbeddingProvider(),
        embedder_label="fake-lexical",
        doc_keys=SLICE,
        sizes=(256, 512),
    )


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac31_end_to_end_run_produces_the_sweep_and_provenance(
    small_run: dict[str, Any], tmp_path: Path
) -> None:
    run = small_run
    assert set(run["configs"]) == {"uniform-256", "uniform-512", "mixed"}
    assert list(run["configs"]["mixed"]["thresholds"]) == [
        f"{t:.2f}" for t in scoring.DEFAULT_THRESHOLDS
    ]
    cell = run["configs"]["uniform-512"]["thresholds"]["0.30"]
    for key in (
        "recall_at_k",
        "precision_at_k",
        "mrr",
        "unanswerable_with_chunks",
        "duplicate_share",
        "context_coverage",
        "context_tokens_per_question",
    ):
        assert key in cell
    assert cell["recall_at_k"] is not None and cell["recall_at_k"] > 0  # the lexical fake finds
    assert cell["leaks"] == 0
    assert run["configs"]["uniform-256"]["chunks"] >= run["configs"]["uniform-512"]["chunks"]
    prov = run["provenance"]
    assert len(prov["dataset_hash"]) == 64 and len(prov["corpus_hash"]) == 64
    assert prov["embedding_model"] == "fake-lexical" and prov["top_k"] == 5
    assert run["baseline_eligible"] is False and "NOT A BASELINE" in run["status_note"]
    # A stricter threshold never returns more chunks for unanswerable questions.
    shares = [
        run["configs"]["uniform-512"]["thresholds"][f"{t:.2f}"]["unanswerable_with_chunks"]
        for t in scoring.DEFAULT_THRESHOLDS
    ]
    assert shares == sorted(shares, reverse=True)
    md, js = runner.write_outputs(run, tmp_path)
    text = md.read_text(encoding="utf-8")
    assert "NOT A BASELINE" in text
    assert "Sweep: mixed" in text
    assert json.loads(js.read_text(encoding="utf-8"))["kind"] == "layer-b-benchmark"
    # Policy A and C: every metric is labelled primary or diagnostic, the verdict has the three
    # classes and the owner review is pending.
    assert "Recall@5 (primary)" in text and "Context Coverage (primary)" in text
    for label in ("Precision@5", "MRR", "Document Recall@5", "Unanswerable With Chunks"):
        assert f"{label} (diagnostic)" in text
    assert "Duplicate Share (diagnostic)" in text and "Context Tokens (diagnostic)" in text
    assert "owner review: pending" in text
    assert run["metric_classes"]["recall_at_k"] == "primary"
    assert run["metric_classes"]["mrr"] == "diagnostic"
    assert run["verdict"]["owner_review"] == "pending"
    # Policy D: no combined score and no selected threshold anywhere in the results or the report.
    assert "balance" not in text.lower() and "balance" not in json.dumps(run).lower()
    assert "best_" not in json.dumps(run["conclusions"])
    with pytest.raises(runner.BaselineRefused):
        runner.write_baseline(run, 1, tmp_path)  # a fake run is never a baseline
    assert not (tmp_path / "baseline-v1.json").exists()


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac31_threshold_filter_equals_the_sql_threshold(
    engine: AsyncEngine, session_factory: Factory
) -> None:
    provider = LexicalFakeEmbeddingProvider()
    docs = runner.corpus_documents()
    keys = SLICE
    docs = {k: docs[k] for k in keys}
    extracted = await runner.extract_documents(keys)
    plan = runner.build_plans(keys, (512,), include_mixed=False)[0]
    chunks = runner.chunk_plan(plan, extracted)
    vectors = await runner.embed_unique(provider, [c.text for v in chunks.values() for c in v])
    key_by_id = await runner.build_index(session_factory, docs, plan, chunks, vectors, provider)
    samples = runner.select_samples(load_dataset(), keys)[:12]
    qv = await runner.embed_unique(provider, [s.question for s in samples])
    floor = await runner.retrieve_all(session_factory, provider, samples, qv, key_by_id)
    for threshold in (0.15, 0.30, 0.45):
        sql = await runner.retrieve_all(
            session_factory, provider, samples, qv, key_by_id, min_similarity=threshold
        )
        for s in samples:
            assert [h.ref for h in scoring.at_threshold(floor[s.id], threshold)] == [
                h.ref for h in sql[s.id]
            ], (s.id, threshold)


# --- Comparison tool --------------------------------------------------------------------------


def _eligible(run: dict[str, Any]) -> dict[str, Any]:
    """Test-only: pretend a run used the real model, to exercise the comparison policy."""
    out = copy.deepcopy(run)
    out["baseline_eligible"] = True
    return out


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac33_comparison_classifies_findings_and_fails_only_on_hard_fails(
    small_run: dict[str, Any], tmp_path: Path
) -> None:
    baseline = _eligible(small_run)
    same = cmp.compare(baseline, _eligible(small_run))
    assert same.exit_code == 0 and same.candidates == []
    assert same.verdict.overall == "owner_review_pending"

    # A primary-metric decrease is a regression_review candidate. It is listed with no numeric
    # cut-off, does not fail the run and leaves the owner review pending.
    worse = _eligible(small_run)
    cell = worse["configs"]["uniform-512"]["thresholds"]["0.30"]
    cell["recall_at_k"] = (cell["recall_at_k"] or 0) - 0.001
    result = cmp.compare(baseline, worse)
    assert result.exit_code == 0
    assert [d.metric for d in result.candidates] == ["recall_at_k"]
    assert result.verdict.overall == "review_required" and result.verdict.owner_review == "pending"
    text = cmp.render(result)
    assert "regression_review" in text and "Recall@5" in text and "owner review: pending" in text
    assert "hard_fail: 0" in text

    # --review-delta (unset by default) only decides what is listed as a candidate.
    assert cmp.compare(baseline, worse, review_delta=0.01).candidates == []
    cell["recall_at_k"] = (cell["recall_at_k"] or 0) - 0.10
    assert cmp.compare(baseline, worse, review_delta=0.01).exit_code == 0
    assert len(cmp.compare(baseline, worse, review_delta=0.01).candidates) == 1

    # Context Coverage is the second primary metric.
    covered = _eligible(small_run)
    covered["configs"]["mixed"]["thresholds"]["0.30"]["context_coverage"] = 0.0
    assert {d.metric for d in cmp.compare(baseline, covered).candidates} <= {"context_coverage"}

    # Diagnostic metrics are reported and never a rejection or a review candidate.
    noisier = _eligible(small_run)
    noisy_cell = noisier["configs"]["mixed"]["thresholds"]["0.30"]
    noisy_cell["unanswerable_with_chunks"] = (noisy_cell["unanswerable_with_chunks"] or 0) + 0.2
    noisy_cell["context_tokens_per_question"] = 99999.0
    noisy_cell["mrr"] = 0.0
    noisy = cmp.compare(baseline, noisier)
    assert noisy.exit_code == 0 and noisy.candidates == []
    assert "Unanswerable With Chunks" in cmp.render(noisy)

    # A forbidden-source retrieval is a hard failure, listed by question and source.
    leaky = _eligible(small_run)
    leak = {
        "question": "LB-47",
        "department": "sales",
        "source": "fin-budget-process",
        "page": 2,
        "similarity": 0.51,
        "classification": "hard_fail",
    }
    leaky_cell = leaky["configs"]["uniform-256"]["thresholds"]["0.15"]
    leaky_cell["leaks"] = 1
    leaky_cell["leak_details"] = [leak]
    leak_result = cmp.compare(baseline, leaky)
    assert leak_result.exit_code == 1
    hard = leak_result.verdict.of_kind("hard_fail")
    assert len(hard) == 1 and "LB-47" in hard[0].detail and "fin-budget-process" in hard[0].detail
    assert "LB-47" in cmp.render(leak_result)

    # The command line: review candidates and a pending owner review exit 0, a hard failure 1.
    base_path, new_path = tmp_path / "b.json", tmp_path / "n.json"
    base_path.write_text(json.dumps(baseline), encoding="utf-8")
    new_path.write_text(json.dumps(worse), encoding="utf-8")
    assert cmp.main([str(base_path), str(new_path)]) == 0
    new_path.write_text(json.dumps(leaky), encoding="utf-8")
    assert cmp.main([str(base_path), str(new_path)]) == 1


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac31_comparison_refuses_changed_conditions_and_fake_runs(
    small_run: dict[str, Any], tmp_path: Path
) -> None:
    baseline = _eligible(small_run)
    changed = _eligible(small_run)
    changed["provenance"]["dataset_hash"] = "0" * 64
    refused = cmp.compare(baseline, changed)
    assert refused.exit_code == 2 and "dataset_hash" in refused.incompatible[0]
    model = _eligible(small_run)
    model["provenance"]["embedding_model"] = "other-model"
    assert cmp.compare(baseline, model).exit_code == 2
    assert cmp.compare(small_run, baseline).exit_code == 2  # a fake run is not a baseline
    assert cmp.compare(baseline, small_run).exit_code == 2
    # The command line returns the same codes.
    base_path, new_path = tmp_path / "b.json", tmp_path / "n.json"
    base_path.write_text(json.dumps(baseline), encoding="utf-8")
    new_path.write_text(json.dumps(changed), encoding="utf-8")
    assert cmp.main([str(base_path), str(new_path)]) == 2
    new_path.write_text(json.dumps(_eligible(small_run)), encoding="utf-8")
    assert cmp.main([str(base_path), str(new_path)]) == 0


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac31_a_baseline_version_is_immutable(
    small_run: dict[str, Any], tmp_path: Path
) -> None:
    real = _eligible(small_run)
    path = runner.write_baseline(real, 1, tmp_path)
    assert json.loads(path.read_text(encoding="utf-8"))["baseline"]["version"] == 1
    with pytest.raises(runner.BaselineRefused):
        runner.write_baseline(real, 1, tmp_path)
    runner.write_baseline(real, 2, tmp_path)


def _label(label_id: str) -> Sample:
    return next(s for s in load_dataset() if s.id == label_id)


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac31_an_alternate_source_earns_full_recall_and_coverage() -> None:
    """LB-15: the budget calendar on page 3 states the same date as page 1 (corrected label)."""
    sample = _label("LB-15")
    alt = scoring.Hit(
        "fin-budget-process", 3, 0.9, "Draft submissions |15 October| Consolidation", 6
    )
    result = scoring.score([sample], {sample.id: [alt]}, 0.0)
    assert result["recall_at_k"] == 1.0
    assert result["context_coverage"] == 1.0
    assert result["mrr"] == 1.0
    miss = scoring.Hit("fin-budget-process", 2, 0.9, "Purchases above 10,000 USD", 4)
    none = scoring.score([sample], {sample.id: [miss]}, 0.0)
    assert none["recall_at_k"] == 0.0
    assert none["context_coverage"] == 0.0


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac31_an_alternate_never_hides_a_missing_fact() -> None:
    """LB-43: the handbook covers the tools half only. The access half stays required."""
    sample = _label("LB-43")
    handbook = scoring.Hit(
        "hr-handbook", 11, 0.9, "Software may only be installed from the company catalogue.", 9
    )
    result = scoring.score([sample], {sample.id: [handbook]}, 0.0)
    assert result["recall_at_k"] == 0.0  # onboarding p.2 still carries the access fact
    assert result["context_coverage"] == 0.5  # one of the two spans is covered
