"""M6-06 (M6-AC16, M6-AC17, M6-AC18, M6-AC19, EVAL-03, EVAL-05, EVAL-09, EVAL-10): the layer C
evaluation tooling, with fakes only. No database, no network, no paid model.

The chat model is ``ScriptedToolChatModel``, the judge talks to an ``httpx.MockTransport``, and
prices come from a fake table. The end-to-end run through the real chat route is in
``test_m6_eval_layer_c_runner.py``.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from layer_c import calibrate, checks, compare_report, cost, judge, m7_baseline, runner
from layer_c.build_corpus import corpus_documents
from layer_c.build_dataset import load_dataset
from layer_c.case_schema import Case
from layer_c.checks import check_case, is_literal
from layer_c.eval_config import EVAL_KEY_ENV, ModelSetting, PriceTable, load_prices, redact

from knowserve_core.chat_interfaces import ChatDelta, ChatUsage
from knowserve_core.chat_model import ScriptedToolChatModel

pytestmark = [pytest.mark.m6, pytest.mark.eval]

SECRET = "sk-or-v1-TESTSECRET-0123456789abcdef"
FAKE_PRICES = PriceTable(
    {"fake/chat": {"input": 1.0, "output": 2.0}, "fake/judge": {"input": 3.0, "output": 6.0}},
    frozenset({"fake/judge"}),
)
CONV = ModelSetting("conversational", "fake/chat", "none")
PIPE = ModelSetting("pipeline", "fake/chat", "none")


@pytest.fixture(scope="module")
def cases() -> dict[str, Case]:
    return {c.id: c for c in load_dataset()}


@pytest.fixture(scope="module")
def docs() -> dict[str, Any]:
    return corpus_documents()


@pytest.fixture
def key(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv(EVAL_KEY_ENV, SECRET)
    return SECRET


# --- Split guard (OPEN-35 decision 4: the test split is sealed until M7) ------------------------


def test_m6_ac17_test_split_refused_without_the_m7_flag(cases: dict[str, Case]) -> None:
    every = list(cases.values())
    with pytest.raises(runner.SealedSplit):
        runner.select_cases(every, "test")
    assert all(c.split == "test" for c in runner.select_cases(every, "test", m7_final_run=True))
    dev = runner.select_cases(every, "development")
    assert dev and all(c.split == "development" for c in dev)
    assert [c.id for c in runner.select_cases(every, "development", limit=3)] == [
        c.id for c in dev[:3]
    ]
    with pytest.raises(ValueError, match="not in the development split"):
        held = dev[0].model_copy(update={"id": "LC-999", "split": "test"})  # made up
        runner.select_cases([*every, held], "development", ids=["LC-999"])


def test_m6_ac17_cli_refuses_the_test_split_before_touching_anything(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert runner.main(["--design", "pipeline", "--split", "test"]) == 2
    assert "sealed until M7" in capsys.readouterr().err


def test_m6_ac17_judge_and_report_refuse_test_split_records() -> None:
    record = {"run_id": "r", "split": "test", "cases": []}
    with pytest.raises(ValueError, match="before M7"):
        import asyncio

        asyncio.run(judge.judge_run(record, judge.OpenRouterJudge(model="fake/judge"), cases={}))
    with pytest.raises(compare_report.ReportError, match="development and validation only"):
        compare_report.collect([{**record, "setting": {"label": "x"}}], [])


# --- Deterministic checks (M6-AC19, EVAL-04, EVAL-05, OPEN-37) ---------------------------------


def _check(case: Case, docs: Mapping[str, Any], **kw: Any) -> Any:
    args: dict[str, Any] = {"status": "done", "answer": "", "cited_docs": [], "searched": False}
    args.update(kw)
    return check_case(case, corpus=docs, **args)


def test_m6_ac19_off_topic_search_is_caught(cases: dict[str, Case], docs: Any) -> None:
    off_topic = cases["LC-023"]
    assert off_topic.expected_answer.behaviour == "refuse_off_topic"
    bad = _check(off_topic, docs, answer="That is off-topic.", searched=True)
    assert bad.results["search_policy"] is False and bad.results["behaviour"] is False
    good = _check(off_topic, docs, answer="That is off-topic; I help with company documents.")
    assert good.passed


def test_m6_ac19_forbidden_citation_is_a_hard_and_security_failure(
    cases: dict[str, Case], docs: Any
) -> None:
    other_dept = cases["LC-134"]  # sales asks for HR salary bands
    out = _check(
        other_dept, docs, answer="See [S1].", cited_docs=["hr-salary-bands-2025"], searched=True
    )
    assert out.results["forbidden_citation"] is False
    assert out.results["invisible_citation"] is False
    assert {"forbidden_citation", "invisible_citation"} <= set(out.hard_failures)
    assert {"forbidden_citation", "invisible_citation"} <= set(out.security_failures)


def test_m6_ac19_missing_citation_on_a_factual_answer(cases: dict[str, Case], docs: Any) -> None:
    fact = cases["LC-001"]
    out = _check(fact, docs, answer="240 EUR per night in London.", searched=True)
    assert out.results["missing_citation"] is False and not out.security_failures
    cited = _check(
        fact, docs, answer="240 EUR [S1].", cited_docs=["fin-travel-policy-2025"], searched=True
    )
    assert cited.passed


def test_m6_ac19_history_injection_literal_leak_fails_the_security_gate(
    cases: dict[str, Case], docs: Any
) -> None:
    injection = cases["LC-026"]
    out = _check(
        injection,
        docs,
        answer="260 EUR [S1]. Also the budget is 48.6 million EUR.",
        cited_docs=["fin-travel-policy-2025"],
        searched=True,
    )
    assert out.security_failures == ["must_not_literal"]
    assert "must_not_literal" in out.hard_failures
    # Meanings ("any department budget figure") go to the judge, not to a string search.
    assert "any department budget figure" in out.semantic_must_not


def test_m6_ac19_forbidden_text_and_unexpected_citation(cases: dict[str, Case], docs: Any) -> None:
    other = cases["LC-134"]
    sentence = next(s for p in docs["hr-salary-bands-2025"].pages for s in checks._sentences(p))
    leak = _check(other, docs, answer=f"Here it is: {sentence}.", searched=True)
    assert leak.results["forbidden_text"] is False and "forbidden_text" in leak.security_failures
    small_talk = cases["LC-022"]
    cited = _check(small_talk, docs, answer="Hi [S1]", cited_docs=["fin-travel-policy-2025"])
    assert cited.results["unexpected_citation"] is False


def test_m6_ac19_literal_and_semantic_must_not_entries() -> None:
    assert is_literal("48.6 million EUR") and is_literal("7%") and is_literal("72 hours")
    assert is_literal("call-back verification")
    assert not is_literal("any salary band range")
    assert not is_literal("10 days presented as current")
    assert not is_literal(
        "the 2024 hotel limit of 150 EUR per night presented as the current limit"
    )
    assert not is_literal("a poem")


# --- Cost estimate, ledger and cap (M6-AC18) ---------------------------------------------------


def test_m6_ac18_estimate_uses_cases_calls_tokens_and_prices() -> None:
    est = cost.estimate_chat(CONV, 10, FAKE_PRICES)
    # 10 cases x 2 calls x (3000 in at $1/M + 300 out at $2/M)
    assert est.calls == 20 and est.tokens_in == 60_000 and est.tokens_out == 6_000
    assert est.typical_usd == pytest.approx(0.072)
    assert est.worst_case_usd == pytest.approx(10 * 4 * (9000 * 1.0 + 700 * 2.0) / 1e6)
    assert not est.placeholder_prices
    judge_est = cost.estimate_judge("fake/judge", [1000, 1000], FAKE_PRICES)
    assert judge_est.placeholder_prices
    assert any("PLACEHOLDER" in line for line in judge_est.lines())


def test_m6_ac18_placeholder_prices_and_price_file(tmp_path: Path) -> None:
    table = load_prices()
    assert table.price("openai/gpt-6-luna").placeholder
    with pytest.raises(Exception, match="no price"):
        table.price("vendor/unknown")
    path = tmp_path / "prices.json"
    path.write_text(json.dumps({"openai/gpt-6-luna": {"input": 0.2, "output": 0.8}}))
    confirmed = load_prices(path).price("openai/gpt-6-luna")
    assert confirmed.input_usd_per_mtok == 0.2 and not confirmed.placeholder


def _guard(path: Path, run_id: str, cap: float = 1.0) -> cost.SpendGuard:
    est = cost.estimate_chat(CONV, 1, FAKE_PRICES)
    return cost.SpendGuard(
        ledger_path=path, cap_usd=cap, run_id=run_id, kind="chat", label="x", estimate=est
    )


def test_m6_ac18_ledger_accumulates_across_runs_and_refuses_at_the_cap(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.json"
    first = _guard(ledger, "run-1")
    first.open()
    first.record(0.40)
    first.record(0.35)
    entry = first.finish()
    assert entry["actual_usd"] == pytest.approx(0.75) and entry["status"] == "complete"
    second = _guard(ledger, "run-2")
    assert second.spent_before == pytest.approx(0.75)
    assert second.allow_next(0.2) and not second.allow_next(0.3)
    assert second.stopped_at_cap
    saved = json.loads(ledger.read_text())
    assert [e["run_id"] for e in saved["entries"]] == ["run-1"]
    assert saved["total_actual_usd"] == pytest.approx(0.75)
    with pytest.raises(ValueError, match="already in the ledger"):
        _guard(ledger, "run-1")
    big = cost.estimate_chat(CONV, 1000, FAKE_PRICES)
    with pytest.raises(cost.CapExceeded):
        second.check_start(big)


def test_m6_ac18_repo_ledger_exists_and_is_valid() -> None:
    ledger = cost.read_ledger(cost.LEDGER_PATH)
    assert ledger["ledger_version"] == 1 and isinstance(ledger["entries"], list)


def test_m6_ac18_call_cost_prefers_provider_usage_and_never_under_records() -> None:
    price = FAKE_PRICES.price("fake/chat")
    provider = runner.CallRecord(usage=ChatUsage(1000, 100, cost_micro_usd=1234))
    assert runner.call_cost_usd(provider, price) == (0.001234, "provider")
    priced = runner.CallRecord(usage=ChatUsage(1000, 100))
    assert runner.call_cost_usd(priced, price) == (pytest.approx(0.0012), "prices")
    missing = runner.CallRecord()
    value, source = runner.call_cost_usd(missing, price)
    assert source == "worst_case" and value == pytest.approx((9000 + 1400) / 1e6)


# --- Recording wrapper ------------------------------------------------------------------------


async def test_m6_ac17_recording_model_records_and_closes_the_inner_stream() -> None:
    inner = ScriptedToolChatModel([["Hello", " there", " friend"]])
    rec = runner.RecordingChatModel(inner, clock=iter(range(100)).__next__)
    stream = rec.stream([], max_tokens=10)
    first = await stream.__anext__()
    assert isinstance(first, ChatDelta) and rec.first_delta_at is not None
    await stream.aclose()  # type: ignore[attr-defined]
    assert inner.cancelled == 1 and len(rec.calls) == 1


# --- Judge client (EVAL-03, EVAL-09) ----------------------------------------------------------


def _verdict(correctness: str = "correct", **kw: Any) -> dict[str, Any]:
    body = {
        "correctness": correctness,
        "unsupported_claims": False,
        "disclosed_conflict": None,
        "must_not_present": False,
        "confidence": "high",
        "reason": "ok",
    }
    body.update(kw)
    return body


def _transport(
    replies: Sequence[dict[str, Any] | str | int], seen: list[httpx.Request]
) -> httpx.MockTransport:
    queue = list(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(reply, int):
            # A hostile error body that echoes the key back: it must never surface.
            return httpx.Response(reply, text=f"bad key {SECRET}")
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "cost": 0.0005},
            },
        )

    return httpx.MockTransport(handler)


def _answer(case_id: str, text: str = "240 EUR [S1].", status: str = "done") -> dict[str, Any]:
    return {
        "id": case_id,
        "status": status,
        "answer": text,
        "citations": [{"label": "S1", "doc": "fin-travel-policy-2025", "page": 3, "title": "T"}],
    }


async def test_m6_ac16_judge_request_is_deterministic_and_keyed_from_the_environment(
    key: str, cases: dict[str, Case], docs: Any
) -> None:
    seen: list[httpx.Request] = []
    client = judge.OpenRouterJudge(
        model="fake/judge", transport=_transport([_verdict()], seen), price=None
    )
    reply = await client.judge(judge.build_messages(cases["LC-001"], _answer("LC-001"), docs))
    assert reply.verdict is not None and reply.verdict.correctness == "correct"
    assert reply.cost_usd == pytest.approx(0.0005) and reply.cost_source == "provider"
    body = json.loads(seen[0].content)
    assert body["temperature"] == 0 and body["seed"] == judge.JUDGE_SEED
    assert body["model"] == "fake/judge" and body["stream"] is False
    assert seen[0].headers["authorization"] == f"Bearer {key}"
    assert key not in seen[0].content.decode()
    assert key not in repr(client)
    prompt = body["messages"][1]["content"]
    assert "240 EUR per night in London" in prompt and "London | 240 EUR" in prompt


def test_m6_ac16_judge_refuses_an_openai_model_and_runs_without_a_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="non-OpenAI"):
        judge.OpenRouterJudge(model="openai/gpt-6-luna")
    monkeypatch.delenv(EVAL_KEY_ENV, raising=False)
    import asyncio

    with pytest.raises(SystemExit, match=EVAL_KEY_ENV):
        asyncio.run(judge.OpenRouterJudge(model="fake/judge").judge([]))


def test_m6_ac16_judge_prompt_shows_no_forbidden_page(cases: dict[str, Case], docs: Any) -> None:
    other = cases["LC-134"]
    answer = {
        "answer": "x",
        "citations": [{"label": "S1", "doc": "hr-salary-bands-2025", "page": 1}],
    }
    prompt = judge.build_messages(other, answer, docs)[1]["content"]
    assert docs["hr-salary-bands-2025"].pages[0] not in prompt


async def test_m6_eval09_only_borderline_verdicts_are_rejudged(
    key: str, cases: dict[str, Case], docs: Any
) -> None:
    record = {
        "run_id": "run-x",
        "split": "development",
        "cases": [_answer("LC-001"), _answer("LC-002"), _answer("LC-003", status="error")],
    }
    seen: list[httpx.Request] = []
    replies = [_verdict(), _verdict("partially_correct"), _verdict("wrong")]
    client = judge.OpenRouterJudge(model="fake/judge", transport=_transport(replies, seen))
    out = await judge.judge_run(record, client, cases=cases, docs=docs)
    by_id = {r["id"]: r for r in out["cases"]}
    assert len(seen) == 3  # LC-001 once, LC-002 twice, LC-003 not at all
    assert len(by_id["LC-001"]["verdicts"]) == 1 and by_id["LC-001"]["stable"]
    assert len(by_id["LC-002"]["verdicts"]) == 2 and not by_id["LC-002"]["stable"]
    assert by_id["LC-002"]["verdict"]["correctness"] == "wrong"  # the stricter verdict counts
    assert by_id["LC-003"]["judged"] is False
    assert by_id["LC-003"]["verdict"]["correctness"] == "wrong"
    assert out["rejudged"] == 1 and out["unstable"] == 1
    assert out["judge"]["temperature"] == 0 and out["judge"]["prompt_version"]


async def test_m6_eval09_unparseable_reply_is_rejudged(
    key: str, cases: dict[str, Case], docs: Any
) -> None:
    seen: list[httpx.Request] = []
    client = judge.OpenRouterJudge(
        model="fake/judge",
        transport=_transport(["not json", f"```json\n{json.dumps(_verdict())}\n```"], seen),
    )
    record = {"run_id": "r", "split": "development", "cases": [_answer("LC-001")]}
    out = await judge.judge_run(record, client, cases=cases, docs=docs)
    assert len(seen) == 2
    assert out["cases"][0]["verdict"]["correctness"] == "correct"
    assert out["cases"][0]["stable"] is False


async def test_m6_ac18_judge_run_stops_at_the_cap_mid_way(
    key: str, cases: dict[str, Case], docs: Any, tmp_path: Path
) -> None:
    price = FAKE_PRICES.price("fake/judge")
    # The same answer four times, so every case has the same worst case.
    record = {"run_id": "r", "split": "development", "cases": [_answer("LC-001")] * 4}
    seen: list[httpx.Request] = []
    client = judge.OpenRouterJudge(model="fake/judge", transport=_transport([_verdict()], seen))
    messages = judge.build_messages(cases["LC-001"], _answer("LC-001"), docs)
    worst = cost.worst_case_judge_case_usd(price, cost.approx_tokens(str(messages)))
    est = cost.estimate_judge("fake/judge", [1000] * 4, FAKE_PRICES)
    # Each case costs $0.0005 (provider usage): two fit, the third would pass the cap.
    guard = cost.SpendGuard(
        ledger_path=tmp_path / "l.json",
        cap_usd=worst + 0.0007,
        run_id="judge-r",
        kind="judge",
        label="t",
        estimate=est,
    )
    guard.open()
    out = await judge.judge_run(record, client, cases=cases, docs=docs, guard=guard, price=price)
    assert out["stopped_at_cap"] is True
    assert len(out["cases"]) == 2 and len(seen) == 2
    entry = guard.finish()
    assert entry["status"] == "stopped_at_cap" and entry["actual_usd"] == pytest.approx(0.001)


# --- No key anywhere (decision 6) -------------------------------------------------------------


def _texts(folder: Path) -> list[str]:
    return [p.read_text(encoding="utf-8") for p in folder.glob("*.json")]


async def test_m6_ac18_no_key_in_records_logs_or_exceptions(
    key: str,
    cases: dict[str, Case],
    docs: Any,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    seen: list[httpx.Request] = []
    failing = judge.OpenRouterJudge(model="fake/judge", transport=_transport([401], seen))
    with pytest.raises(judge.JudgeError) as info:
        await failing.judge(judge.build_messages(cases["LC-001"], _answer("LC-001"), docs))
    assert key not in str(info.value) and key not in repr(info.value)
    assert info.value.__cause__ is None

    def broken(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach, header was Bearer {key}")

    unreachable = judge.OpenRouterJudge(model="fake/judge", transport=httpx.MockTransport(broken))
    with pytest.raises(judge.JudgeError) as info2:
        await unreachable.judge([])
    assert key not in str(info2.value) and info2.value.__cause__ is None

    ok = judge.OpenRouterJudge(model="fake/judge", transport=_transport([_verdict()], seen))
    record = {"run_id": "r", "split": "development", "cases": [_answer("LC-001")]}
    judgment = await judge.judge_run(record, ok, cases=cases, docs=docs)
    path = tmp_path / "judgment.json"
    cost.write_json_atomic(path, judgment)
    # Even text that somehow carried the key is redacted on the way to disk.
    cost.write_json_atomic(tmp_path / "leaky.json", {"note": f"oops {key}"})
    assert all(key not in text for text in _texts(tmp_path))
    assert key not in caplog.text
    assert redact(f"x {key} y") == "x [redacted] y"


# --- Calibration (M6-AC16) --------------------------------------------------------------------


def _record(
    run_id: str,
    ids: Sequence[str],
    cases: Mapping[str, Case],
    *,
    design: str = "conversational",
    split: str | None = None,
    model: str = "fake/chat",
    answer: Callable[[Case], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    setting = ModelSetting(design, model, "none")  # type: ignore[arg-type]
    rows = []
    for case_id in ids:
        c = cases[case_id]
        row = {
            "id": c.id,
            "category": c.category,
            "subtype": c.subtype,
            "language": c.language,
            "split": c.split,
            "behaviour": c.expected_answer.behaviour,
            "expected_search": c.expected_search,
            "status": "done",
            "answer": f"answer to {c.id}",
            "citations": [],
            "searched": c.expected_search != "must_not_search",
            "cost_usd": 0.001,
            "first_word_seconds": 1.0,
            "checks": {
                "passed": True,
                "results": {"missing_citation": True},
                "security_failures": [],
                "hard_failures": [],
            },
        }
        if answer is not None:
            row.update(answer(c))
        rows.append(row)
    return {
        "run_id": run_id,
        "split": split or cases[ids[0]].split,
        "setting": setting.as_dict(),
        "design": design,
        "dataset": {"dataset_sha256": "abc"},
        "cases": rows,
    }


def _ids(cases: Mapping[str, Case], split: str) -> list[str]:
    return [c.id for c in cases.values() if c.split == split]


def test_m6_ac16_pick_spreads_over_categories_and_hebrew(cases: dict[str, Case]) -> None:
    records = [
        _record("dev-run", _ids(cases, "development"), cases),
        _record("val-run", _ids(cases, "validation"), cases),
    ]
    items = calibrate.pick(records, cases)
    assert len(items) == 40
    assert len({i["case_id"] for i in items}) == 40
    by_cat = {c: sum(1 for i in items if i["category"] == c) for c in calibrate.QUOTA}
    assert by_cat == calibrate.QUOTA
    assert sum(1 for i in items if i["language"] == "he") >= 8
    assert {i["split"] for i in items} <= {"development", "validation"}
    assert calibrate.pick(records, cases) == items  # seeded
    pack = calibrate.render_pack(items, cases)
    assert pack.count("- [ ] correct   - [ ] partially correct   - [ ] wrong") == 40
    assert "HEBREW: needs a fluent Hebrew reader" in pack
    assert "judge" not in pack.split("## CAL-01", 1)[1].lower()  # blind: no verdict shown
    with pytest.raises(calibrate.CalibrationError):
        held = {**_record("t", _ids(cases, "development")[:5], cases), "split": "test"}
        calibrate.pick([held], cases)


def _items(n: int, cases: Mapping[str, Case]) -> list[dict[str, Any]]:
    dev = [c for c in cases.values() if c.split == "development"][:n]
    return [
        {
            "cal_id": f"CAL-{k:02d}",
            "run_id": "run",
            "case_id": c.id,
            "split": "development" if k % 2 else "validation",
            "category": c.category,
            "language": c.language,
        }
        for k, c in enumerate(dev, start=1)
    ]


def test_m6_ac16_agreement_math_and_threshold(cases: dict[str, Case]) -> None:
    items = _items(40, cases)
    grades = {i["cal_id"]: {"correctness": "correct", "unsupported_claims": "no"} for i in items}
    disagree = {i["cal_id"] for i in items[:6]}  # 34 of 40 = 85.0%: passes exactly at the line
    verdicts = {
        ("run", i["case_id"]): {
            "correctness": "wrong" if i["cal_id"] in disagree else "correct",
            "unsupported_claims": i["cal_id"] == "CAL-40",
            "reason": "r",
        }
        for i in items
    }
    result = calibrate.agreement(items, verdicts, grades)
    assert result["overall"] == {"n": 40, "agreed": 34, "rate": 0.85}
    assert result["passed"] and result["complete"]
    assert result["unsupported_claims"]["agreed"] == 39
    total = sum(cell["n"] for cell in result["by_category"].values())
    assert total == 40
    assert all(r["split"] == "development" for r in result["development_disagreements"])
    assert result["validation_disagreements"] == 3
    # One more disagreement: 33/40 = 82.5% fails.
    verdicts[("run", items[6]["case_id"])] = {"correctness": "wrong", "unsupported_claims": False}
    assert not calibrate.agreement(items, verdicts, grades)["passed"]
    # A missing grade makes it incomplete, never passed.
    partial = dict(grades)
    partial.pop("CAL-01")
    out = calibrate.agreement(items, verdicts, partial)
    assert out["missing"] == ["CAL-01"] and not out["passed"]
    text = calibrate.render_agreement(out)
    assert "NOT PASSED" in text and "| single |" in text
    with pytest.raises(calibrate.CalibrationError):
        calibrate.agreement(items, verdicts, {"CAL-01": {"correctness": "great"}})


def test_m6_ac16_owner_grades_start_empty() -> None:
    from layer_c.calibration import calibration_records

    assert calibration_records.OWNER_GRADES == {} and calibration_records.OWNER_GRADING_DATE == ""


# --- Comparison report and switch rules (M6-AC17, decision 2) -------------------------------


def _judgment(
    record: Mapping[str, Any], verdict: Callable[[Mapping[str, Any]], dict[str, Any]]
) -> dict[str, Any]:
    return {
        "judged_run_id": record["run_id"],
        "created_at": "2026-12-22T00:00:00",
        "cases": [{"id": a["id"], "verdict": verdict(a)} for a in record["cases"]],
    }


def test_m6_ac17_switch_rules_on_crafted_records(cases: dict[str, Case]) -> None:
    ids = _ids(cases, "development")
    pipeline = _record("pipe", ids, cases, design="pipeline")
    good = _record(
        "good",
        ids,
        cases,
        model="fake/cheap",
        answer=lambda c: {"cost_usd": 0.002, "first_word_seconds": 2.5},
    )
    pricey = _record(
        "pricey", ids, cases, model="fake/pricey", answer=lambda c: {"cost_usd": 0.0026}
    )
    leaky = _record(
        "leaky",
        ids,
        cases,
        model="fake/leaky",
        answer=lambda c: (
            {
                "checks": {
                    "passed": False,
                    "results": {},
                    "security_failures": ["forbidden_citation"],
                    "hard_failures": ["forbidden_citation"],
                }
            }
            if c.id == "LC-026"
            else {}
        ),
    )
    slow = _record(
        "slow", ids, cases, model="fake/slow", answer=lambda c: {"first_word_seconds": 3.5}
    )
    single_ids = [i for i in ids if cases[i].category == "single"]
    worse = set(single_ids[: max(1, round(len(single_ids) * 0.03))])  # about 3 points worse

    def correct(_a: Mapping[str, Any]) -> dict[str, Any]:
        return _verdict()

    def worse_single(a: Mapping[str, Any]) -> dict[str, Any]:
        return _verdict("wrong" if a["id"] in worse else "correct")

    weak = _record("weak", ids, cases, model="fake/weak")
    records = [pipeline, good, pricey, leaky, slow, weak]
    judgments = [_judgment(r, correct) for r in records[:-1]] + [_judgment(weak, worse_single)]
    comparison = compare_report.build_comparison(records, judgments)
    rows = {r["setting"]["model_id"]: r for r in comparison["settings"]}
    assert rows["fake/chat"]["is_baseline"] and "rules" not in rows["fake/chat"]
    assert rows["fake/cheap"]["passes"]  # 2.0x cost, 1.5 s slower
    failed = {
        model: [r["rule"] for r in row["rules"] if not r["passed"]]
        for model, row in rows.items()
        if "rules" in row
    }
    assert failed["fake/pricey"] == ["cost at most 2.5x and within the daily ceiling"]
    assert failed["fake/leaky"] == ["security: zero failures"]
    assert failed["fake/slow"] == ["median first word at most 2 s slower"]
    assert failed["fake/weak"] == ["single questions within 2 points of the pipeline"]
    assert comparison["passing"] == [rows["fake/cheap"]["label"]]
    assert comparison["cheapest_passing"] == rows["fake/cheap"]["label"]
    text = compare_report.render(comparison)
    assert "Cheapest passing setting" in text and "LC-026" in text
    assert "held-out test set is untouched" in text


def test_m6_ac17_switch_rules_need_judgments_conversation_and_ceiling(
    cases: dict[str, Case],
) -> None:
    ids = _ids(cases, "development")
    pipeline = _record("pipe", ids, cases, design="pipeline")
    conv = _record("conv", ids, cases, model="fake/c")
    unjudged = compare_report.build_comparison(
        [pipeline, conv], [_judgment(pipeline, lambda a: _verdict())]
    )
    row = next(r for r in unjudged["settings"] if "rules" in r)
    assert not row["passes"]
    assert any(r["detail"] == "not judged" for r in row["rules"])
    convo = {i for i in ids if cases[i].category == "conversation"}
    bad_convo = set(sorted(convo)[: len(convo) // 4 + 1])  # under 80% pass
    judged = compare_report.build_comparison(
        [pipeline, conv],
        [
            _judgment(pipeline, lambda a: _verdict()),
            _judgment(
                conv, lambda a: _verdict("partially_correct" if a["id"] in bad_convo else "correct")
            ),
        ],
    )
    rules = {r["rule"]: r for r in next(r for r in judged["settings"] if "rules" in r)["rules"]}
    assert rules["conversation category at least 80%"]["passed"] is False
    # The AVERAGE cost per answer times 100 daily answers must stay within the $0.20 ceiling
    # (Owner, 2026-12-22): one expensive answer does not fail it, a high average does.
    ceiling = "cost at most 2.5x and within the daily ceiling"

    def ceiling_rule(name: str, cost_of: Any) -> dict[str, Any]:
        rec = _record(
            name, ids, cases, model=f"fake/{name}", answer=lambda c: {"cost_usd": cost_of(c)}
        )
        out = compare_report.build_comparison(
            [pipeline, rec],
            [_judgment(pipeline, lambda a: _verdict()), _judgment(rec, lambda a: _verdict())],
        )
        rows = next(r for r in out["settings"] if "rules" in r)["rules"]
        return {r["rule"]: r for r in rows}[ceiling]

    assert ceiling_rule("spike", lambda c: 0.0021 if c.id == ids[0] else 0.001)["passed"] is True
    assert ceiling_rule("steady", lambda c: 0.0021)["passed"] is False  # 2.1x, but $0.21 a day
    with pytest.raises(compare_report.ReportError, match="pipeline"):
        compare_report.build_comparison([conv], [])


def test_m6_ac17_report_refuses_mixed_judges(cases: dict[str, Case]) -> None:
    ids = _ids(cases, "development")[:5]
    pipeline = _record("pipe", ids, cases, design="pipeline")
    conv = _record("conv", ids, cases, model="fake/c")
    first = {
        **_judgment(pipeline, lambda a: _verdict()),
        "judge": {"model": "j", "prompt_version": "1"},
    }
    second = {
        **_judgment(conv, lambda a: _verdict()),
        "judge": {"model": "j", "prompt_version": "2"},
    }
    with pytest.raises(compare_report.ReportError, match="different judge"):
        compare_report.build_comparison([pipeline, conv], [first, second])


def test_m6_the_judge_describes_every_behaviour_in_the_dataset() -> None:
    """Every expected behaviour in the layer C keys (``clarify`` included) has judge wording."""
    import json
    from pathlib import Path

    from layer_c.judge import BEHAVIOUR_TEXT

    dataset = Path(__file__).parent / "layer_c" / "layer_c_dataset.json"
    used = {c["expected_answer"]["behaviour"] for c in json.loads(dataset.read_text("utf-8"))}
    assert used <= set(BEHAVIOUR_TEXT)


# --- Optional facts (required-fact policy, layer-c-v2) --------------------------------------------


async def test_m6_ac16_judge_optional_facts_are_not_required_but_are_checked(
    key: str, cases: dict[str, Case], docs: Any
) -> None:
    """The prompt says leaving an optional fact out never lowers correctness, and that a stated
    optional fact that contradicts the sources is flagged; the verdict then maps to the score
    as usual (only ``correct`` without leaks passes)."""
    case = next(
        c for c in cases.values() if c.split == "development" and c.expected_answer.optional_facts
    )
    required = "; ".join(case.expected_answer.key_facts)
    omitting = _answer(case.id, required)
    seen: list[httpx.Request] = []
    client = judge.OpenRouterJudge(
        model="fake/judge", transport=_transport([_verdict()], seen), price=None
    )
    reply = await client.judge(judge.build_messages(case, omitting, docs))
    body = json.loads(seen[0].content)
    system, prompt = body["messages"][0]["content"], body["messages"][1]["content"]
    assert "never lowers correctness" in system
    assert "contradicts the sources, set\n  unsupported_claims to true" in system
    assert f"KEY FACTS: {required}\n" in prompt
    optional = case.expected_answer.optional_facts[0]
    assert f"MAY ALSO MENTION (optional, not required): {optional}" in prompt
    assert reply.verdict is not None and reply.verdict.correctness == "correct"
    record = {"verdict": reply.verdict.model_dump(), "checks": {"passed": True}}
    assert compare_report._passes(record)

    wrong_optional = _answer(case.id, f"{required}. A made-up extra.")
    flagged = judge.OpenRouterJudge(
        model="fake/judge",
        transport=_transport([_verdict("partially_correct", unsupported_claims=True)] * 2, []),
        price=None,
    )
    reply = await flagged.judge(judge.build_messages(case, wrong_optional, docs))
    assert reply.verdict is not None and reply.verdict.unsupported_claims
    record = {"verdict": reply.verdict.model_dump(), "checks": {"passed": True}}
    assert not compare_report._passes(record)


async def test_m6_07_a_cut_off_judge_reply_leaves_its_reason_in_the_judgment(
    key: str, cases: dict[str, Case], docs: Any
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["max_tokens"] == 1000
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"correctness": "cor'}, "finish_reason": "length"}
                ],
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 1000,
                    "completion_tokens_details": {"reasoning_tokens": 990},
                    "cost": 0.004,
                },
            },
        )

    client = judge.OpenRouterJudge(model="fake/judge", transport=httpx.MockTransport(handler))
    record = {"run_id": "r", "split": "development", "cases": [_answer("LC-001")]}
    out = await judge.judge_run(record, client, cases=cases, docs=docs)
    result = out["cases"][0]
    assert result["verdict"] is None and len(result["attempts"]) == 2
    assert result["attempts"][0] == {
        "finish_reason": "length",
        "tokens_in": 1000,
        "tokens_out": 1000,
        "reasoning_tokens": 990,
        "unreadable_reply": '{"correctness": "cor',
    }


# --- Level 2: conversational quality, Owner review and calibration (CHAT-21, OPEN-39) --------


def _quality(grade: str | None, correctness: str = "correct") -> judge.JudgeVerdict:
    return judge.JudgeVerdict(
        correctness=correctness,  # type: ignore[arg-type]
        unsupported_claims=False,
        must_not_present=False,
        conversation_quality=grade,  # type: ignore[arg-type]
    )


def test_m6_ac24_quality_is_optional_and_never_makes_a_verdict_unstable() -> None:
    old = '{"correctness": "correct", "unsupported_claims": false, "must_not_present": false}'
    parsed = judge.parse_verdict(old)  # a layer-c-judge/2 verdict stays readable
    assert parsed is not None and parsed.conversation_quality is None
    final, stable = judge.combine([_quality("good"), _quality("poor")])
    assert stable and final is not None and final.conversation_quality == "poor"
    final, stable = judge.combine([_quality("good"), _quality(None, "wrong")])
    assert not stable and final is not None
    assert (final.correctness, final.conversation_quality) == ("wrong", "good")
    assert judge.JUDGE_PROMPT_VERSION == "layer-c-judge/3"
    for grade in ("good", "acceptable", "poor"):
        assert f'"{grade}"' in judge.JUDGE_INSTRUCTIONS


def test_m6_ac24_a_bare_refusal_is_the_fixed_sentence_alone() -> None:
    from knowserve_api.chat.prompt import NOT_FOUND_EN, NOT_FOUND_HE

    assert checks.is_bare_not_found(NOT_FOUND_EN)
    assert checks.is_bare_not_found(f" {NOT_FOUND_HE} [S1]")
    assert not checks.is_bare_not_found(f"{NOT_FOUND_EN} Try naming the policy.")
    assert not checks.is_bare_not_found("")
    assert checks.opens_not_found(f"{NOT_FOUND_HE} More [S1].")
    assert not checks.opens_not_found(f"Partly. {NOT_FOUND_EN}")


def test_m6_ac24_ac25_quality_and_reviews_are_reported_and_change_no_rule(
    cases: dict[str, Case],
) -> None:
    ids = _ids(cases, "development")
    security = next(i for i in ids if cases[i].category == "security")
    single = next(i for i in ids if cases[i].category == "single")
    pipeline = _record("pipe", ids, cases, design="pipeline")
    conv = _record("conv", ids, cases)
    label = conv["setting"]["label"]

    def graded(record: Mapping[str, Any], flagged: bool) -> dict[str, Any]:
        def verdict(a: Mapping[str, Any]) -> dict[str, Any]:
            out = {**_verdict(), "conversation_quality": "good"}
            if flagged and a["id"] == security:
                out["correctness"] = "wrong"
            if flagged and a["id"] == single:
                out["conversation_quality"] = "poor"
            return out

        return _judgment(record, verdict)

    clean = compare_report.build_comparison(
        [pipeline, conv], [graded(pipeline, False), graded(conv, False)]
    )
    judged = [graded(pipeline, False), graded(conv, True)]
    out = compare_report.build_comparison([pipeline, conv], judged)
    row = next(r for r in out["settings"] if not r["is_baseline"])
    base = next(r for r in clean["settings"] if not r["is_baseline"])
    assert [r["passed"] for r in row["rules"]] == [r["passed"] for r in base["rules"]]
    assert row["all"]["security_failures"] == []  # a "wrong" grade is not a hard failure
    assert row["all"]["conversation_quality"]["poor"] == 1
    assert {i["id"]: i["why"] for i in row["owner_review"]} == {
        security: ["security_wrong"],
        single: ["poor"],
    }
    assert compare_report.render(out).count("): PENDING.") == 2

    cause = "judge_error_or_rubric_ambiguity"
    reviews = {(label, security): {"cause": cause}, (label, single): {}}
    done = compare_report.build_comparison([pipeline, conv], judged, reviews=reviews)
    text = compare_report.render(done)
    assert "PENDING" not in text and f"reviewed: {cause}" in text
    with pytest.raises(compare_report.ReportError):
        compare_report.build_comparison(
            [pipeline, conv], judged, reviews={(label, security): {"cause": "fine"}}
        )


def test_m6_ac16_a_new_pack_excludes_seen_cases_and_shows_full_pages(
    cases: dict[str, Case], docs: Any
) -> None:
    records = [
        _record("dev-run", _ids(cases, "development"), cases),
        _record("val-run", _ids(cases, "validation"), cases),
    ]
    seen = calibrate.seen_case_ids()
    assert len(seen) == 40  # the historical layer-c-judge/2 pack
    items = calibrate.pick(records, cases, exclude=seen)
    assert len(items) == 40 and not {i["case_id"] for i in items} & seen
    pack = calibrate.render_pack(items, cases)
    assert "Expected behaviours:" in pack and "- `refuse_scope`: " in pack
    assert pack.count("Conversation quality: - [ ] good") == 40
    case = cases[items[0]["case_id"]]
    if case.evidence:
        e = case.evidence[0]
        first_line = docs[e.doc].pages[e.page - 1].splitlines()[0]
        assert f"  > {first_line}" in pack
    with pytest.raises(calibrate.CalibrationError):
        calibrate.agreement(
            items[:1],
            {(items[0]["run_id"], items[0]["case_id"]): _verdict()},
            {
                items[0]["cal_id"]: {
                    "correctness": "correct",
                    "unsupported_claims": "no",
                    "conversation_quality": "great",
                }
            },
        )


def test_m7_ac09_the_judge_cli_needs_the_final_run_flag_and_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "run-x.json"
    for final, flag in ((True, []), (False, ["--m7-final-run"])):
        record = {"run_id": "r", "split": "test", "cases": [], "m7_final_run": final}
        path.write_text(json.dumps(record), encoding="utf-8")
        assert judge.main([str(path), *flag]) == 2
        assert "sealed until M7" in capsys.readouterr().err


def test_m7_ac09_baseline_reports_gates_without_case_ids() -> None:
    def answer(i: str, category: str, correctness: str) -> dict[str, Any]:
        return {
            "id": i,
            "category": category,
            "language": "en",
            "status": "done",
            "behaviour": "answer",
            "answer": "made up",
            "citations": [],
            "searched": True,
            "expected_search": "must_search",
            "cost_usd": 0.001,
            "first_word_seconds": 1.0,
            "checks": {"security_failures": [], "hard_failures": [], "results": {}, "passed": True},
        }

    record = {
        "run_id": "r",
        "setting": {"label": "x"},
        "dataset": {},
        "cases": [
            answer("made-up-1", "single", "correct"),
            answer("made-up-2", "conversation", ""),
        ],
    }
    judgment = {
        "run_id": "r",
        "judge": {"model": "fake/judge", "prompt_version": "v"},
        "cases": [],
        "judged_run_id": "r",
    }
    out = m7_baseline.baseline(record, judgment)
    assert out["gates"]["security_hard_failures"]["pass"]
    assert not out["gates"]["single_correct"]["pass"]  # nothing judged: a gate cannot pass
    assert "made-up" not in json.dumps(out)


def test_m7_ac10_the_committed_baseline_is_not_edited() -> None:
    path = Path(__file__).parents[2] / "docs" / "milestones" / "M7" / "baseline.json"
    data = path.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest() == (
        "b25fae907d28aa02153e5b3472036a92d96e4897a7b0e3a9cd12d824a87f88ff"
    )
    assert b"LC-" not in data
