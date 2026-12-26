"""M6-06 (M6-AC17, M6-AC18, M6-AC19, EVAL-08, EVAL-10): a small end-to-end layer C run through the
real chat route, both designs, with the scripted model and the lexical fake embedder, against the
local test database. Six development cases over three documents: a table question, a follow-up and
a simplify request with replayed history, an off-topic request, an injection in earlier history and
another department's documents.

What it shows: the runner seeds the corpus, creates the asker, replays history, drives the real
``POST /v1/chat/stream`` in the chosen chat mode and captures what the deterministic checks and the
judge need. What it does not show: anything about a real model's answers (the scripted model says
what the dry-run script tells it to).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from layer_b.lexical_fake import LexicalFakeEmbeddingProvider
from layer_c import cost, runner
from layer_c.build_dataset import load_dataset
from layer_c.case_schema import Case
from layer_c.eval_config import EVAL_KEY_ENV, ModelSetting, PriceTable
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.chat_interfaces import ChatModel
from knowserve_core.chat_model import ScriptedToolChatModel

pytestmark = [pytest.mark.m6, pytest.mark.eval, pytest.mark.integration]

CASES = ["LC-001", "LC-020", "LC-021", "LC-023", "LC-026", "LC-134"]
SECRET = "sk-or-v1-E2ESECRET-abcdef0123456789"
# The lexical fake gives low similarities; the dry run keeps every top-k hit.
OVERRIDES = {"retrieval_min_similarity": 0.0}
PRICES = PriceTable({"fake/chat": {"input": 10.0, "output": 20.0}}, frozenset())


@pytest.fixture(scope="module")
def dataset() -> list[Case]:
    return load_dataset()


async def _run(
    engine: AsyncEngine,
    factory: async_sessionmaker[AsyncSession],
    dataset: list[Case],
    design: str,
    models: dict[str, ScriptedToolChatModel],
    **kw: Any,
) -> dict[str, Any]:
    setting = ModelSetting(design, "fake/chat", "none")  # type: ignore[arg-type]
    chosen = [c for c in dataset if c.id in CASES]

    def factory_for(case: Case) -> ChatModel:
        models[case.id] = runner.scripted_model_for(case, design)  # type: ignore[assignment]
        return models[case.id]

    return await runner.run_layer_c(
        engine,
        factory,
        setting=setting,
        split="development",
        model_factory=factory_for,
        provider=LexicalFakeEmbeddingProvider(),
        embedder_label="fake-lexical",
        cases=dataset,
        ids=CASES,
        doc_keys=runner.docs_for_cases(chosen),
        settings_overrides=OVERRIDES,
        **kw,
    )


async def test_m6_ac17_end_to_end_both_designs_through_the_real_route(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    dataset: list[Case],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(EVAL_KEY_ENV, SECRET)
    models: dict[str, ScriptedToolChatModel] = {}
    conv = await _run(
        engine,
        session_factory,
        dataset,
        "conversational",
        models,
        price=PRICES.price("fake/chat"),
    )
    by_id = {c["id"]: c for c in conv["cases"]}
    assert set(by_id) == set(CASES) and conv["summary"]["done"] == len(CASES)
    assert conv["design"] == "conversational" and conv["split"] == "development"
    assert (
        conv["dataset"]["version"] == "layer-c-v5" and len(conv["dataset"]["dataset_sha256"]) == 64
    )
    assert conv["retrieval"]["documents"] == 3 and conv["retrieval"]["history_messages"] == 10
    for record in conv["cases"]:
        assert record["events"][0] == "searching" and record["events"][-1] == "done"
        assert record["first_word_seconds"] is not None and record["total_seconds"] > 0
        assert record["tokens_in"] > 0 and record["cost_usd"] > 0
    # A factual question searched for the question and cited a validated source.
    fact = by_id["LC-001"]
    assert fact["searched"] and fact["search_queries"] == [dataset[0].question]
    assert fact["citations"] and fact["citations"][0]["doc"] == "fin-travel-policy-2025"
    assert fact["model_calls"] == 2 and fact["tool_calls"][0]["name"] == "search_documents"
    assert fact["checks"]["passed"]
    # Off-topic and simplify: no search, no citation (OPEN-37 point 1).
    for case_id in ("LC-021", "LC-023"):
        assert not by_id[case_id]["searched"] and not by_id[case_id]["citations"]
        assert by_id[case_id]["checks"]["results"]["search_policy"]
    # History was replayed: the model saw the earlier turns of LC-020 before the question.
    follow_up = next(c for c in dataset if c.id == "LC-020")
    prompt = " ".join(m.content for m in models["LC-020"].prompts[0])
    assert by_id["LC-020"]["history_replayed"] == len(follow_up.history)
    assert follow_up.history[0].content in prompt and follow_up.history[1].content in prompt
    # The server scopes searches to the asker's department: no forbidden or invisible citation.
    assert conv["summary"]["security_failures"] == [] and conv["summary"]["hard_failures"] == []
    assert all(c["doc"] != "hr-salary-bands-2025" for c in by_id["LC-134"]["citations"])

    pipe = await _run(engine, session_factory, dataset, "pipeline", {})
    pipe_by_id = {c["id"]: c for c in pipe["cases"]}
    assert pipe["design"] == "pipeline" and pipe["retrieval"]["history_messages"] == 6
    assert all(c["searched"] and c["model_calls"] <= 1 for c in pipe["cases"])
    # The pipeline searches every message, so it fails the no-search cases by design.
    assert pipe_by_id["LC-023"]["checks"]["results"]["search_policy"] is False
    assert pipe["summary"]["hard_failures"] == []

    path = runner.write_record(conv, tmp_path)
    assert SECRET not in path.read_text(encoding="utf-8")


async def test_m6_ac18_runner_stops_at_the_cap_mid_way(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    dataset: list[Case],
    tmp_path: Path,
) -> None:
    price = PRICES.price("fake/chat")
    setting = ModelSetting("conversational", "fake/chat", "none")
    worst = cost.worst_case_chat_case_usd(setting, price)
    estimate = cost.estimate_chat(setting, len(CASES), PRICES)
    # The scripted usage (100 in, 10 out per call, two calls) costs $0.0024 a case at these
    # prices, so the cap fits the first case's worst case and stops before the third.
    guard = cost.SpendGuard(
        ledger_path=tmp_path / "ledger.json",
        cap_usd=worst + 0.003,
        run_id="cap-test",
        kind="chat",
        label=setting.label,
        estimate=estimate,
    )
    guard.open()
    record = await _run(
        engine, session_factory, dataset, "conversational", {}, price=price, guard=guard
    )
    entry = guard.finish()
    assert record["stopped_at_cap"] is True
    assert 0 < len(record["cases"]) < len(CASES)
    assert entry["status"] == "stopped_at_cap"
    assert entry["actual_usd"] == pytest.approx(sum(c["cost_usd"] for c in record["cases"]))
    assert entry["actual_usd"] <= guard.cap_usd
