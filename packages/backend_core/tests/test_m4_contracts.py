"""M4-01 tests: the chat contract without a database (docs/milestones/M4/plan.md section 7).

Covers the gate rule (CHAT-20, M4-AC26/AC29), the SSE wire schemas (M4-AC06 shape), the fake chat
model (CHAT-12 support), the configuration guards (M4-AC25) and that every new key is documented.
Behavior of the slices is tested by the slices.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from knowserve_core.chat_contract import (
    AI_CHAT_STATE_DEFAULT,
    AI_CHAT_STATES,
    SSE_EVENT_MODELS,
    SSE_EVENT_NAMES,
    SSE_KEEPALIVE,
    TERMINAL_EVENTS,
    DeltaEvent,
    DoneCitation,
    DoneEvent,
    ErrorEvent,
    GeneratingEvent,
    SearchingEvent,
    chat_busy,
    conversation_not_found,
    decide_gate,
    format_sse_event,
    parse_ai_chat_state,
)
from knowserve_core.chat_interfaces import (
    ChatDelta,
    ChatModel,
    ChatModelError,
    ChatUsage,
    PromptMessage,
    StreamAdmission,
)
from knowserve_core.chat_model import FakeChatModel, build_chat_model
from knowserve_core.identity import IdentityKind
from knowserve_core.settings import Settings
from knowserve_core.stream_admission import PostgresStreamAdmission

pytestmark = [pytest.mark.m4, pytest.mark.chat]

ROOT = Path(__file__).resolve().parents[3]
KINDS: tuple[IdentityKind, ...] = ("demo", "registered", "admin")
ID = "00000000-0000-4000-8000-000000000001"


def _settings(**overrides: object) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        **overrides,
    )


# --- The gate rule (CHAT-20, M4-AC26, M4-AC29) ---------------------------------------------------


@pytest.mark.parametrize("override", [False, True])
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("state", AI_CHAT_STATES)
def test_m4_ac29_gate_table_covers_every_state_override_and_identity(
    state: str, kind: IdentityKind, override: bool
) -> None:
    decision = decide_gate(state, override_active=override, identity_kind=kind)
    if override:
        # The emergency override outranks all three states, even for the Admin under `enabled`.
        assert (decision.allowed, decision.reason) == (False, "emergency_override")
    elif state == "enabled":
        assert (decision.allowed, decision.reason) == (True, "ok")
    elif state == "admin_only":
        assert decision.allowed is (kind == "admin")
        assert decision.reason == ("ok" if kind == "admin" else "admin_only")
    else:
        # `disabled` refuses everyone, the Admin included.
        assert (decision.allowed, decision.reason) == (False, "ai_disabled")


@pytest.mark.parametrize(
    "value", [None, "", "ENABLED", " enabled", "enabled ", "on", "true", "1", 1, True, b"enabled"]
)
def test_m4_ac26_unknown_or_malformed_state_counts_as_disabled(value: object) -> None:
    assert parse_ai_chat_state(value) == "disabled"
    assert decide_gate(value, override_active=False, identity_kind="admin").allowed is False


def test_m4_ac26_the_default_state_is_disabled_and_there_are_exactly_three_states() -> None:
    assert AI_CHAT_STATE_DEFAULT == "disabled"
    assert AI_CHAT_STATES == ("disabled", "admin_only", "enabled")
    for state in AI_CHAT_STATES:
        assert parse_ai_chat_state(state) == state


# --- SSE wire schemas (plan 7.4) -----------------------------------------------------------------


def test_m4_sse_event_names_are_fixed_and_two_are_terminal() -> None:
    assert SSE_EVENT_NAMES == ("searching", "generating", "delta", "done", "error")
    assert TERMINAL_EVENTS == ("done", "error")
    assert set(SSE_EVENT_MODELS) == set(SSE_EVENT_NAMES)
    assert SSE_KEEPALIVE.startswith(":") and SSE_KEEPALIVE.endswith("\n\n")


def test_m4_sse_event_is_one_data_line_even_when_the_answer_has_newlines() -> None:
    event = DeltaEvent(text="line one\nline two\r\ndata: injected\n\nevent: done")
    wire = format_sse_event("delta", event)
    lines = wire.split("\n")
    assert lines[0] == "event: delta"
    assert lines[1].startswith("data: ")
    assert lines[2:] == ["", ""]
    assert json.loads(lines[1][len("data: ") :]) == {"text": event.text}


def test_m4_sse_done_event_carries_validated_citations_only() -> None:
    done = DoneEvent(
        message_id=ID,  # type: ignore[arg-type]
        text="It is 30 days [S1].",
        citations=[DoneCitation(label="S1", document_id=ID, page=2, title="Policy")],  # type: ignore[arg-type]
        usage_available=True,
    )
    payload = json.loads(format_sse_event("done", done).split("data: ", 1)[1])
    assert payload["citations"] == [
        {"label": "S1", "document_id": ID, "page": 2, "title": "Policy"}
    ]
    for bad in ("S0", "s1", "S", "S1x", "1", " S1"):
        with pytest.raises(ValidationError):
            DoneCitation(label=bad, document_id=ID, page=1, title="t")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DoneCitation(label="S1", document_id=ID, page=0, title="t")  # type: ignore[arg-type]


def test_m4_sse_events_reject_extra_fields_and_the_wrong_model() -> None:
    with pytest.raises(ValidationError):
        DeltaEvent(text="x", department_id="d")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        ErrorEvent(code="NOT_A_CODE", message="m")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        GeneratingEvent(sources=-1)
    assert GeneratingEvent(sources=0).sources == 0  # M6, OPEN-36 point 6
    with pytest.raises(TypeError):
        format_sse_event("done", DeltaEvent(text="x"))
    search = SearchingEvent(conversation_id=ID, message_id=ID)  # type: ignore[arg-type]
    assert format_sse_event("searching", search).startswith("event: searching\ndata: {")


def test_m4_error_event_codes_are_the_documented_ones() -> None:
    codes = ErrorEvent.model_json_schema()["properties"]["code"]["enum"]
    assert set(codes) == {
        "GENERATION_FAILED",
        "ANSWER_TIMEOUT",
        "SOURCE_ACCESS_CHANGED",
        "AI_UNAVAILABLE",
        "RETRIEVAL_FAILED",
        "ANSWER_TRUNCATED",
    }


def test_m4_new_error_codes_have_fixed_statuses() -> None:
    busy, missing = chat_busy(), conversation_not_found()
    assert (busy.status_code, busy.code) == (429, "CHAT_BUSY")
    assert (missing.status_code, missing.code) == (404, "CONVERSATION_NOT_FOUND")


# --- Fake chat model (CHAT-12, CHAT-16) ----------------------------------------------------------

PROMPT = [PromptMessage("system", "rules"), PromptMessage("user", "question")]


async def _collect(model: FakeChatModel) -> list[object]:
    return [item async for item in model.stream(PROMPT, max_tokens=700)]


async def test_m4_fake_model_streams_pieces_then_usage_and_records_the_prompt() -> None:
    model = FakeChatModel(("a ", "b"), usage=ChatUsage(10, 2, cost_micro_usd=7))
    items = await _collect(model)
    assert items == [ChatDelta("a "), ChatDelta("b"), ChatUsage(10, 2, cost_micro_usd=7)]
    assert model.calls == 1 and model.completed == 1 and model.cancelled == 0
    assert model.prompts == [tuple(PROMPT)] and model.max_tokens_seen == [700]


async def test_m4_fake_model_can_fail_mid_stream() -> None:
    model = FakeChatModel(("a", "b", "c"), fail_after=2)
    seen: list[object] = []
    with pytest.raises(ChatModelError):
        async for item in model.stream(PROMPT, max_tokens=700):
            seen.append(item)
    assert seen == [ChatDelta("a"), ChatDelta("b")]
    assert model.failed == 1 and model.cancelled == 0 and model.completed == 0


async def test_m4_chat12_fake_model_records_cancellation_of_a_hung_stream() -> None:
    model = FakeChatModel(("a",), hang_after=1)
    seen: list[object] = []

    async def consume() -> None:
        async for item in model.stream(PROMPT, max_tokens=700):
            seen.append(item)

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(consume(), timeout=0.2)
    assert seen == [ChatDelta("a")]
    assert model.cancelled == 1 and model.completed == 0


async def test_m4_chat12_fake_model_records_an_iterator_closed_early() -> None:
    model = FakeChatModel(("a", "b", "c"))
    stream = model.stream(PROMPT, max_tokens=700)
    assert await anext(stream) == ChatDelta("a")
    await stream.aclose()  # type: ignore[attr-defined]
    assert model.cancelled == 1 and model.completed == 0


async def test_m4_fake_model_with_no_usage_reports_none() -> None:
    items = await _collect(FakeChatModel(("a",), usage=None))
    assert items == [ChatDelta("a")]


def test_m4_protocols_are_satisfied_by_the_shipped_implementations() -> None:
    # Checked statically by pyright; this keeps the assignments in the test run.
    model: ChatModel = FakeChatModel()
    admission: StreamAdmission = PostgresStreamAdmission(_settings())
    assert model is not None and admission is not None


# --- Configuration (M4-AC25, ADR 0013 to 0015) ---------------------------------------------------


def test_m4_ac25_defaults_match_the_approved_values() -> None:
    s = _settings()
    assert s.llm_provider == "openrouter"
    assert (s.chat_model, s.chat_reasoning_effort, s.chat_max_output_tokens) == (
        "openai/gpt-6-luna",
        "none",
        700,
    )
    assert (s.chat_max_stream_seconds, s.chat_first_token_timeout_seconds) == (90, 20)
    assert (s.chat_keepalive_seconds, s.chat_revalidate_seconds) == (15, 3)
    assert s.chat_max_in_flight_global == 20 and s.chat_lease_grace_seconds == 30
    assert (s.retrieval_top_k, s.retrieval_min_similarity) == (5, 0.30)
    assert (s.chat_history_messages, s.chat_max_question_chars) == (6, 2000)
    assert s.ai_daily_budget_usd == 0.20
    assert (s.chat_price_input_usd_per_mtok, s.chat_price_output_usd_per_mtok) == (0.10, 0.50)
    assert s.ai_kill_switch is False


def test_m4_ac25_the_fake_llm_is_refused_in_production_and_allowed_locally() -> None:
    with pytest.raises(ValidationError, match="KS_LLM_PROVIDER=fake"):
        _settings(
            env="production",
            llm_provider="fake",
            proxy_shared_secret="x" * 20,
            embedding_provider="openai",
        )
    assert _settings(env="local", llm_provider="fake").llm_provider == "fake"
    assert isinstance(build_chat_model(_settings(llm_provider="fake")), FakeChatModel)


def test_m4_ac25_openrouter_without_a_key_is_refused() -> None:
    with pytest.raises(RuntimeError, match="KS_OPENROUTER_API_KEY"):
        build_chat_model(_settings(llm_provider="openrouter"))


@pytest.mark.parametrize(
    "overrides",
    [
        {"chat_first_token_timeout_seconds": 90},
        {"chat_keepalive_seconds": 90},
        {"chat_revalidate_seconds": 90},
        {"chat_max_question_chars": 2001},
        {"chat_max_in_flight_global": 0},
        {"chat_max_output_tokens": 0},
    ],
)
def test_m4_chat_limits_are_validated(overrides: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        _settings(**overrides)


def test_m4_the_per_user_stream_limit_is_not_a_setting() -> None:
    # One active stream per user is a unique index (ADR 0015), so a setting would only mislead.
    assert "chat_max_in_flight_per_user" not in Settings.model_fields


def test_m4_every_new_setting_is_documented_in_the_config_contract_and_the_env_example() -> None:
    new_fields = [
        name
        for name in Settings.model_fields
        if name.startswith(("chat_", "llm_", "openrouter_", "retrieval_", "ai_daily"))
    ]
    assert len(new_fields) >= 18
    contract = (ROOT / "docs" / "contracts" / "config-and-deploy.md").read_text(encoding="utf-8")
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name in new_fields:
        key = f"KS_{name.upper()}"
        assert key in contract, f"{key} is missing from docs/contracts/config-and-deploy.md"
        assert key in example, f"{key} is missing from .env.example"
