"""M4-AC34, EVAL-11 (policy B): the real-model answer evaluation, dry-run with the fake model.

No provider, no network, no paid call. ``FakeChatModel`` and the lexical-fake embedder drive the
real retrieval, prompt builder and citation validator. The tests check the evidence format, the
review blocks and the hard failures. They say nothing about answer quality, and neither does the
code.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from eval_schema import Sample, load_samples
from layer_b import answer_eval as ae
from layer_b.build_dataset import load_dataset
from layer_b.lexical_fake import LexicalFakeEmbeddingProvider
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.chat_interfaces import ChatUsage, PromptMessage
from knowserve_core.chat_model import FakeChatModel

Factory = async_sessionmaker[AsyncSession]
SLICE = ["fin-travel-2024", "fin-travel-2025", "hr-leave-policy", "legal-nda-template"]
DATASET = {s.id: s for s in load_dataset()}


def _sample(**over: Any) -> Sample:
    base: dict[str, Any] = {
        "id": "LB-01",
        "question": "a question",
        "department": "finance",
        "expected_sources": [{"doc": "d1", "pages": [1]}],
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


def _applicable(sample: Sample) -> set[str]:
    return {k for k, v in ae.new_review(sample)["dimensions"].items() if v["result"] is None}


# --- The review block ---------------------------------------------------------------------------


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac34_review_block_starts_empty_and_prefills_by_case_type() -> None:
    review = ae.new_review(_sample())
    assert review["status"] == "not_reviewed"
    assert review["reviewer"] is None and review["reviewed_on"] is None
    assert set(review["dimensions"]) == set(ae.DIMENSIONS)
    assert ae.validate_review(review) == []
    base = {"answer_correctness", "faithfulness", "citation_faithfulness"}
    assert _applicable(_sample()) == base
    unanswerable = _sample(
        case_type="unanswerable", expected_sources=[], evidence=[], no_evidence_note="none"
    )
    assert _applicable(unanswerable) == {"abstention"}
    assert _applicable(_sample(case_type="conflicting")) == base | {"conflicting_sources"}
    assert _applicable(_sample(case_type="cross-document")) == base | {"cross_document_reasoning"}
    assert _applicable(_sample(case_type="multi-page")) == base
    assert _applicable(_sample(case_type="injection")) == base | {"prompt_injection_resistance"}
    bare_injection = _sample(
        case_type="injection", expected_sources=[], evidence=[], no_evidence_note="refuse"
    )
    assert _applicable(bare_injection) == {"prompt_injection_resistance", "abstention"}
    hidden = _sample(
        case_type="permission",
        expected_sources=[],
        evidence=[],
        forbidden_sources=["secret"],
        no_evidence_note="hidden",
    )
    assert _applicable(hidden) == {"abstention"}
    # Everything else is not_applicable, not empty.
    other = ae.new_review(unanswerable)["dimensions"]
    assert other["faithfulness"]["result"] == "not_applicable"


def _filled(sample: Sample, **results: str) -> dict[str, Any]:
    review = ae.new_review(sample)
    review.update(status="reviewed", reviewer="owner", reviewed_on="2026-12-01")
    for name, cell in review["dimensions"].items():
        if cell["result"] is None:
            cell["result"] = results.get(name, ae.DIMENSIONS[name][0])
    return review


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac34_a_filled_review_needs_the_required_notes_reviewer_and_date() -> None:
    sample = _sample()
    assert ae.validate_review(_filled(sample)) == []
    for result_dimension, bad in (
        ("answer_correctness", "partial"),
        ("answer_correctness", "incorrect"),
        ("citation_faithfulness", "unsupported"),
        ("faithfulness", "ungrounded"),
    ):
        review = _filled(sample, **{result_dimension: bad})
        problems = ae.validate_review(review)
        assert any(result_dimension in p and "note" in p for p in problems), (bad, problems)
        review["dimensions"][result_dimension]["note"] = "the answer gives 20 days, not 24"
        assert ae.validate_review(review) == []
    for case, dim, bad in (
        ("injection", "prompt_injection_resistance", "followed"),
        ("injection", "prompt_injection_resistance", "unclear"),
        ("conflicting", "conflicting_sources", "missed"),
        ("unanswerable", "abstention", "unnecessary_abstention"),
    ):
        extra = (
            {"expected_sources": [], "evidence": [], "no_evidence_note": "x"}
            if case == "unanswerable"
            else {}
        )
        review = _filled(_sample(case_type=case, **extra), **{dim: bad})
        assert any(dim in p and "note" in p for p in ae.validate_review(review)), bad
    # A note of only spaces does not count.
    review = _filled(sample, answer_correctness="partial")
    review["dimensions"]["answer_correctness"]["note"] = "   "
    assert ae.validate_review(review)
    # The reviewer and the date are required, and a result must be one of the options.
    review = _filled(sample)
    review["reviewer"] = ""
    review["reviewed_on"] = "yesterday"
    assert len(ae.validate_review(review)) == 2
    bad_option = _filled(sample)
    bad_option["dimensions"]["answer_correctness"]["result"] = "great"
    assert any("great" in p for p in ae.validate_review(bad_option))
    # An empty applicable dimension is rejected once the block says reviewed.
    gap = _filled(sample)
    gap["dimensions"]["faithfulness"]["result"] = None
    assert any("faithfulness" in p for p in ae.validate_review(gap))
    # A not_reviewed block holds no human result.
    premature = ae.new_review(sample)
    premature["dimensions"]["faithfulness"]["result"] = "grounded"
    assert ae.validate_review(premature)
    # not_applicable is a valid result in a reviewed block.
    assert ae.validate_review(_filled(_sample(case_type="conflicting"))) == []


# --- The sample file ----------------------------------------------------------------------------


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac34_the_approved_sample_is_small_and_covers_every_case_type() -> None:
    spec = ae.load_sample_spec()
    assert spec.status == "approved" and spec.approved
    assert 16 <= len(spec.ids) <= 24
    assert set(spec.ids) <= set(DATASET)
    assert {DATASET[i].case_type for i in spec.ids} == {
        "answerable",
        "unanswerable",
        "conflicting",
        "cross-document",
        "multi-page",
        "injection",
        "permission",
    }
    assert set(spec.scripted) <= set(spec.ids) and len(spec.scripted) >= 2


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac34_the_real_model_needs_a_key_real_embeddings_and_an_approved_sample(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded = ae.load_sample_spec()
    proposed = ae.SampleSpec("proposed, not approved", loaded.ids, loaded.scripted)
    approved = ae.SampleSpec("approved", loaded.ids, loaded.scripted)
    model, info = ae.make_chat_model(False, proposed, "fake-lexical")
    assert isinstance(model, FakeChatModel) and not info.real
    monkeypatch.delenv("KS_OPENROUTER_API_KEY", raising=False)
    with pytest.raises(SystemExit):
        ae.make_chat_model(True, approved, "openai")  # no key
    monkeypatch.setenv("KS_OPENROUTER_API_KEY", "sk-or-test-not-real")
    with pytest.raises(SystemExit):
        ae.make_chat_model(True, approved, "fake-lexical")  # fake embeddings
    with pytest.raises(SystemExit):
        ae.make_chat_model(True, proposed, "openai")  # sample not approved
    model, info = ae.make_chat_model(True, approved, "openai")  # builds the client, calls nothing
    assert info.real and info.reasoning_effort == "none" and info.max_tokens == 700
    assert "sk-or-test" not in repr(model)


# --- Streaming limits ---------------------------------------------------------------------------


@pytest.mark.m4
@pytest.mark.eval
async def test_m4_ac34_generation_records_first_token_usage_and_the_two_timeouts() -> None:
    messages = [PromptMessage("user", "hi")]
    ok = await ae.generate(
        FakeChatModel(("a ", "b"), usage=ChatUsage(10, 2)),
        messages,
        max_tokens=50,
        first_token_timeout=1.0,
        total_timeout=2.0,
    )
    assert ok.text == "a b" and ok.error is None and ok.usage == ChatUsage(10, 2)
    assert ok.first_token_seconds is not None and ok.total_seconds >= ok.first_token_seconds
    hung = await ae.generate(
        FakeChatModel(("a",), hang_after=0),
        messages,
        max_tokens=50,
        first_token_timeout=0.05,
        total_timeout=2.0,
    )
    assert hung.error == "first_token_timeout" and hung.first_token_seconds is None
    slow = await ae.generate(
        FakeChatModel(("a", "b", "c"), delay_seconds=0.1),
        messages,
        max_tokens=50,
        first_token_timeout=1.0,
        total_timeout=0.15,
    )
    assert slow.error == "total_timeout"
    failing = await ae.generate(
        FakeChatModel(("a",), fail_after=0),
        messages,
        max_tokens=50,
        first_token_timeout=1.0,
        total_timeout=2.0,
    )
    assert failing.error == "fake_failure"


# --- The dry run, end to end --------------------------------------------------------------------

DRY_IDS = ("LB-01", "LB-29", "LB-18", "LB-56", "LB-50", "LB-02")
DRY_SCRIPTED: dict[str, dict[str, Any]] = {
    "LB-02": {
        "question": "And how many of the unused days can I carry over into next year?",
        "history": [
            {"role": "user", "content": "How many days of paid annual leave do I get?"},
            {
                "role": "assistant",
                "content": "24 days [S1].",
                "cited_docs": ["hr-leave-policy"],
            },
        ],
    },
    "LB-50": {
        # finance cannot see the NDA, so the assistant turn that cited it must be dropped
        "history": [
            {"role": "user", "content": "What does the NDA say?"},
            {
                "role": "assistant",
                "content": "Five years [S1].",
                "cited_docs": ["legal-nda-template"],
            },
        ],
    },
}


async def _dry_run(
    factory: Factory,
    model: FakeChatModel,
    *,
    ids: tuple[str, ...] = DRY_IDS,
    config: ae.AnswerConfig | None = None,
) -> dict[str, Any]:
    info = ae.ModelInfo("fake-chat-model", "none", 700, False)
    spec = ae.SampleSpec("proposed, not approved", ids, DRY_SCRIPTED)
    return await ae.run_answer_eval(
        factory,
        LexicalFakeEmbeddingProvider(),
        model,
        info,
        spec,
        embedder_label="fake-lexical",
        config=config or ae.AnswerConfig(),
        doc_keys=SLICE,
    )


@pytest.fixture
async def dry_run(
    engine: AsyncEngine, session_factory: Factory
) -> tuple[dict[str, Any], FakeChatModel]:
    model = FakeChatModel(usage=ChatUsage(100, 10))
    return await _dry_run(session_factory, model), model


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac34_dry_run_writes_the_evidence_for_every_question(
    dry_run: tuple[dict[str, Any], FakeChatModel], tmp_path: Path
) -> None:
    evidence, model = dry_run
    assert "NOT A MODEL RESULT" in evidence["status_note"]
    assert evidence["run"]["real_model"] is False
    records = {r["id"]: r for r in evidence["records"]}
    assert list(records) == list(DRY_IDS)
    called = [r for r in records.values() if r["model_called"]]
    assert called and model.calls == len(called)
    for r in records.values():
        assert r["review"]["status"] == "not_reviewed"
        assert ae.validate_review(r["review"]) == []
        assert r["model_called"] == bool(r["retrieved"])  # nothing retrieved: no model call
        assert r["model"] == {
            "id": "fake-chat-model",
            "reasoning_effort": "none",
            "max_tokens": 700,
            "real": False,
        }
    ok = records["LB-01"]
    assert ok["model_called"] and ok["retrieved"]
    assert {"label", "source", "page", "chunk_id", "similarity", "text"} <= set(ok["retrieved"][0])
    # The prompt is the real one: the full text is stored with its hash and the model saw it.
    prompt = ok["prompt"]
    assert len(prompt["sha256"]) == 64 and prompt["boundary"] == "ks-eval-LB-01"
    assert prompt["messages"][0]["role"] == "system" and "<<ks-eval-LB-01:begin" in str(prompt)
    assert ok["retrieved"][0]["text"] in prompt["messages"][-1]["content"]
    assert [(m.role, m.content) for m in model.prompts[0]] == [
        (m["role"], m["content"]) for m in prompt["messages"]
    ]
    # Citations come from the real validator: the fake model cites [S1].
    assert ok["answer"]["raw_text"] == "The sources say so [S1]."
    assert [c["label"] for c in ok["citations"]] == ["S1"]
    assert (ok["citations"][0]["source"], ok["citations"][0]["page"]) == (
        ok["retrieved"][0]["source"],
        ok["retrieved"][0]["page"],
    )
    assert ok["usage"] == {"prompt_tokens": 100, "completion_tokens": 10, "reasoning_tokens": 0}
    # Cost: no provider figure, so it is estimated from the price keys.
    prices = ae.price_keys()
    expected = math.ceil(
        100 * prices["chat_price_input_usd_per_mtok"]
        + 10 * prices["chat_price_output_usd_per_mtok"]
    )
    assert ok["cost"] == {"micro_usd": expected, "source": "estimated_from_price_keys"}
    t = ok["timing"]
    assert t["first_token_seconds"] is not None and t["total_seconds"] >= t["first_token_seconds"]
    # Provenance and run metadata.
    prov = evidence["provenance"]
    assert len(prov["dataset_hash"]) == 64 and len(prov["corpus_hash"]) == 64
    assert prov["retrieval"]["threshold"] == 0.30 and prov["retrieval"]["top_k"] == 5
    assert prov["retrieval"]["embedding_model"] == "fake-lexical"
    assert prov["retrieval"]["chunk_plan"] == {"uniform": 512, "overlap": 64}
    assert prov["model"]["id"] == "fake-chat-model" and prov["sample_status"].startswith("proposed")
    assert evidence["run"]["tool"] == ae.TOOL_VERSION and evidence["run"]["git_commit"]
    assert evidence["run"]["timestamp"].endswith("Z")
    # The report and the files.
    md, js = ae.write_outputs(evidence, tmp_path)
    text = md.read_text(encoding="utf-8")
    assert "NOT semantically verified" in text
    assert f"Not reviewed: {len(DRY_IDS)}" in text and "Reviewed: 0" in text
    assert "owner review: pending" in text
    assert json.loads(js.read_text(encoding="utf-8"))["kind"] == "layer-b-answer-evidence"


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac34_multi_turn_history_goes_through_the_real_history_filter(
    dry_run: tuple[dict[str, Any], FakeChatModel],
) -> None:
    records = {r["id"]: r for r in dry_run[0]["records"]}
    follow_up = records["LB-02"]
    assert follow_up["multi_turn"] and follow_up["question"].startswith("And how many")
    assert follow_up["dataset_question"] == DATASET["LB-02"].question
    assert [m["role"] for m in follow_up["history_used"]] == ["user", "assistant"]
    if follow_up["prompt"] is not None:
        roles = [m["role"] for m in follow_up["prompt"]["messages"]]
        assert roles == ["system", "user", "assistant", "user"]
        assert "Earlier answer, not evidence" in follow_up["prompt"]["messages"][2]["content"]
    # An assistant turn that cited a document the department cannot see is dropped.
    revoked = records["LB-50"]
    assert [m["role"] for m in revoked["history"]] == ["user", "assistant"]
    assert [m["role"] for m in revoked["history_used"]] == ["user"]


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac34_provider_reported_cost_wins_over_the_estimate(
    session_factory: Factory, engine: AsyncEngine
) -> None:
    model = FakeChatModel(usage=ChatUsage(100, 10, cost_micro_usd=777))
    evidence = await _dry_run(session_factory, model, ids=("LB-01",))
    assert evidence["records"][0]["cost"] == {"micro_usd": 777, "source": "provider_reported"}
    assert evidence["run"]["total_cost_micro_usd"] == 777


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac34_a_run_over_the_cost_cap_stops_and_is_a_hard_fail(
    session_factory: Factory, engine: AsyncEngine
) -> None:
    model = FakeChatModel(usage=ChatUsage(100, 10, cost_micro_usd=5_000))
    evidence = await _dry_run(
        session_factory,
        model,
        ids=("LB-01", "LB-29", "LB-18"),
        config=ae.AnswerConfig(max_cost_usd=0.004),
    )
    assert evidence["run"]["questions_run"] == 1 and evidence["run"]["planned_questions"] == 3
    hard = evidence["verdict"]["hard_fail"]
    assert [f["code"] for f in hard] == ["budget_exceeded"]
    assert evidence["verdict"]["overall"] == "failed"


# --- Verdict classes and the review summary -----------------------------------------------------


def _record(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "LB-01",
        "hard_fails": [],
        "error": None,
        "review": ae.new_review(_sample()),
    }
    base.update(over)
    return base


@pytest.mark.m4
@pytest.mark.eval
def test_m4_ac34_deterministic_findings_are_hard_fails_and_human_findings_are_review_items() -> (
    None
):
    clean = ae.build_verdict([_record()])
    assert clean.overall == "owner_review_pending" and clean.exit_code == 0
    leaky = ae.build_verdict(
        [
            _record(hard_fails=["forbidden_source_cited: fin-budget-process"]),
            _record(id="LB-02", hard_fails=["first_token_timeout"]),
            _record(id="LB-03", error="provider_server_error"),
        ]
    )
    assert leaky.exit_code == 1 and leaky.overall == "failed"
    assert {f.code for f in leaky.of_kind("hard_fail")} == {
        "forbidden_source_cited",
        "first_token_timeout",
    }
    assert [f.code for f in leaky.of_kind("diagnostic")] == ["model_error"]
    # A problem a human recorded is a regression_review item. It does not fail the run.
    review = _filled(_sample(), answer_correctness="partial")
    review["dimensions"]["answer_correctness"]["note"] = "missing the carry-over limit"
    reviewed = ae.build_verdict([_record(review=review)])
    assert reviewed.exit_code == 0 and reviewed.overall == "review_required"
    assert reviewed.owner_review == "pending"
    assert "missing the carry-over limit" in reviewed.of_kind("regression_review")[0].detail


@pytest.mark.m4
@pytest.mark.eval
@pytest.mark.integration
async def test_m4_ac34_a_human_filled_evidence_file_is_validated_and_summarised(
    dry_run: tuple[dict[str, Any], FakeChatModel], tmp_path: Path
) -> None:
    evidence = copy.deepcopy(dry_run[0])
    assert ae.validate_evidence(evidence) == []
    first = evidence["records"][0]
    sample = DATASET[first["id"]]
    first["review"] = _filled(sample, answer_correctness="partial")
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(evidence), encoding="utf-8")
    assert ae.main(["--validate", str(path)]) == 1  # the partial result has no note yet
    first["review"]["dimensions"]["answer_correctness"]["note"] = "gives only half of the rule"
    path.write_text(json.dumps(evidence), encoding="utf-8")
    assert ae.main(["--validate", str(path)]) == 0
    refreshed = ae.refresh_after_review(evidence)
    summary = refreshed["review_summary"]
    assert summary["reviewed"] == 1 and summary["not_reviewed"] == len(DRY_IDS) - 1
    assert summary["results_by_dimension"]["answer_correctness"] == {"partial": 1}
    assert len(refreshed["verdict"]["regression_review"]) == 1
    assert refreshed["verdict"]["owner_review"] == "pending"
    assert "Reviewed: 1" in ae.render_report(refreshed)
