"""Configuration of the layer C evaluation tooling (M6-06): model settings, prices, the judge model
and the cost assumptions of the estimate.

**Placeholders.** The prices and the judge model id below are placeholders that M6-07 confirms
against OpenRouter's model list before the first paid run. They are marked ``PLACEHOLDER`` and
every estimate prints that it used them. A price file (``--prices FILE``, JSON
``{"model/id": {"input": 0.10, "output": 0.50}}``, USD per million tokens) replaces or extends the
table without a code change.

Keys: both the chat model and the judge use the separate evaluation key
``KS_EVAL_OPENROUTER_API_KEY`` (M6 decision 6), read from the environment at call time and never
stored, printed or logged. The production key ``KS_OPENROUTER_API_KEY`` is never used here.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

EVAL_KEY_ENV = "KS_EVAL_OPENROUTER_API_KEY"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

Design = Literal["pipeline", "conversational"]
DESIGNS: tuple[Design, ...] = ("pipeline", "conversational")

# The cap on all evaluation spend, chat and judge together (M6 decision 6, M6-AC18).
DEFAULT_CAP_USD = 15.0

# PLACEHOLDER, confirmed in M6-07: a judge from a non-OpenAI family (decision 5). Any non-OpenAI
# model id can be passed with ``--judge-model``; an ``openai/`` id is refused.
# Owner, 2026-12-23: provisional; kept only if calibration shows >= 85% agreement.
DEFAULT_JUDGE_MODEL = "google/gemini-3.7-flash"

# PLACEHOLDER prices in USD per million tokens, confirmed in M6-07 from OpenRouter's list. The
# ``openai/gpt-6-luna`` values equal the configured production price keys
# (``KS_CHAT_PRICE_INPUT_USD_PER_MTOK`` 0.10, ``..._OUTPUT_...`` 0.50). Unknown models need a
# price file. Provider-reported usage cost, when present, always wins over these for the actual
# spend; these drive the estimate, the worst case of the cap and the fallback.
PLACEHOLDER_PRICES: dict[str, dict[str, float]] = {
    "openai/gpt-6-luna": {"input": 0.10, "output": 0.50},
    DEFAULT_JUDGE_MODEL: {"input": 0.30, "output": 2.50},
}


class PriceError(Exception):
    """No price for a model: an estimate or a cap without a price would be meaningless."""


@dataclass(frozen=True)
class Price:
    input_usd_per_mtok: float
    output_usd_per_mtok: float
    placeholder: bool

    def cost_usd(self, tokens_in: int, tokens_out: int) -> float:
        return (
            tokens_in * self.input_usd_per_mtok + tokens_out * self.output_usd_per_mtok
        ) / 1_000_000


@dataclass(frozen=True)
class PriceTable:
    prices: Mapping[str, Mapping[str, float]]
    placeholder_models: frozenset[str]

    def price(self, model_id: str) -> Price:
        entry = self.prices.get(model_id)
        if entry is None:
            raise PriceError(f"no price for model {model_id!r}; pass a price file with --prices")
        return Price(
            float(entry["input"]), float(entry["output"]), model_id in self.placeholder_models
        )


def load_prices(path: str | Path | None = None) -> PriceTable:
    """The placeholder table, extended or overridden by a JSON price file. A model priced by the
    file is no longer a placeholder."""
    prices: dict[str, dict[str, float]] = {k: dict(v) for k, v in PLACEHOLDER_PRICES.items()}
    placeholders = set(PLACEHOLDER_PRICES)
    if path is not None:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise PriceError("a price file is a JSON object of model id to input/output prices")
        for model_id, entry in raw.items():
            if not isinstance(entry, dict) or {"input", "output"} - set(entry):
                raise PriceError(f"price of {model_id!r} needs 'input' and 'output'")
            prices[str(model_id)] = {
                "input": float(entry["input"]),
                "output": float(entry["output"]),
            }
            placeholders.discard(str(model_id))
    return PriceTable(prices, frozenset(placeholders))


@dataclass(frozen=True)
class ModelSetting:
    """One chat setting to evaluate: the design (chat mode) and, for the model, its id and
    reasoning effort (decision 3: up to four conversational settings are compared in M6-07)."""

    design: Design
    model_id: str
    reasoning_effort: str

    @property
    def label(self) -> str:
        return f"{self.design}:{self.model_id}@{self.reasoning_effort}"

    def as_dict(self) -> dict[str, str]:
        return {
            "design": self.design,
            "model_id": self.model_id,
            "reasoning_effort": self.reasoning_effort,
            "label": self.label,
        }


# --- Cost assumptions of the estimate (typical) and of the cap (worst case) ---------------------


@dataclass(frozen=True)
class CallProfile:
    """Expected model calls per case and tokens per call, for the printed estimate."""

    calls_per_case: float
    tokens_in_per_call: int
    tokens_out_per_call: int


# Typical values (estimates, refined in M6-07 from the first run's usage). The conversational
# design usually makes two calls (search, then answer); its second call carries the sources.
TYPICAL: dict[str, CallProfile] = {
    "pipeline": CallProfile(1.0, 2500, 250),
    "conversational": CallProfile(2.0, 3000, 300),
    "judge": CallProfile(1.2, 3500, 200),  # 1 call per case plus re-judged borderline cases
}

# The evaluation's own assumed worst case of one model call, for its spend cap: 9,000 input and
# ``KS_CHAT_MAX_OUTPUT_TOKENS`` 700. The server's hold default is now 18,000 (OPEN-40); this value
# was not changed with it. The conversational design makes at most
# ``max_searches + 2`` calls per answer (4 with the default of 2 searches).
WORST_CASE_INPUT_TOKENS = 9000
WORST_CASE_OUTPUT_TOKENS = 700
WORST_CASE_CALLS = {"pipeline": 1, "conversational": 4}
# The judge model's thinking is mandatory and counts against this limit: 400 cut some replies off
# before the JSON was complete (M6-07 phase 1). Only used tokens are billed.
JUDGE_MAX_OUTPUT_TOKENS = 1000


def eval_api_key() -> str:
    """The evaluation key, read from the environment at call time. Refuses without it. The value
    is returned to the caller only to put in an Authorization header."""
    key = os.environ.get(EVAL_KEY_ENV, "").strip()
    if not key:
        raise SystemExit(
            f"{EVAL_KEY_ENV} is not set: the Owner sets the evaluation key in their own shell"
        )
    return key


def redact(text: str) -> str:
    """Remove the evaluation key (and the production key) from any text before it is written or
    printed. A safety net: nothing is supposed to put a key in text in the first place."""
    for name in (EVAL_KEY_ENV, "KS_OPENROUTER_API_KEY"):
        value = os.environ.get(name, "").strip()
        if value and len(value) >= 8:
            text = text.replace(value, "[redacted]")
    return text
