"""Cost estimate, spend ledger and cap of the layer C evaluation runs (M6-06, M6-AC18).

Before any paid run the tool prints an estimate (cases x expected calls x tokens x prices) and the
worst case, and runs only with an explicit confirmation flag. Every paid run, chat or judge, is an
entry of the spend ledger (``spend_ledger.json``, committed with the run evidence): run id, kind,
setting, estimate, the actual cost from the provider's reported usage (or the price table when a
call reports none) and whether it was stopped at the cap. A run stops before the next case as soon
as the spend of every ledger entry plus this run's spend plus the worst case of the next case would
exceed the cap (default $15, decision 6). The provider-side $15 limit on the evaluation key is the
second, independent stop.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from layer_c.eval_config import (
    JUDGE_MAX_OUTPUT_TOKENS,
    TYPICAL,
    WORST_CASE_CALLS,
    WORST_CASE_INPUT_TOKENS,
    WORST_CASE_OUTPUT_TOKENS,
    ModelSetting,
    Price,
    PriceTable,
    redact,
)

LEDGER_PATH = Path(__file__).parent / "spend_ledger.json"
LEDGER_VERSION = 1


# --- Estimate ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Estimate:
    kind: str  # "chat" or "judge"
    label: str
    cases: int
    calls: float
    tokens_in: int
    tokens_out: int
    typical_usd: float
    worst_case_usd: float
    placeholder_prices: bool

    def lines(self) -> list[str]:
        out = [
            f"estimate ({self.kind}, {self.label}): {self.cases} cases, about {self.calls:.0f} "
            f"model calls, {self.tokens_in:,} input and {self.tokens_out:,} output tokens",
            f"  typical cost: ${self.typical_usd:.4f}; worst case: ${self.worst_case_usd:.4f}",
        ]
        if self.placeholder_prices:
            out.append("  PRICES ARE PLACEHOLDERS (eval_config.py): confirm them in M6-07")
        return out

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def worst_case_chat_case_usd(setting: ModelSetting, price: Price) -> float:
    calls = WORST_CASE_CALLS[setting.design]
    return calls * price.cost_usd(WORST_CASE_INPUT_TOKENS, WORST_CASE_OUTPUT_TOKENS)


def estimate_chat(setting: ModelSetting, cases: int, prices: PriceTable) -> Estimate:
    price = prices.price(setting.model_id)
    profile = TYPICAL[setting.design]
    calls = cases * profile.calls_per_case
    tokens_in = round(calls * profile.tokens_in_per_call)
    tokens_out = round(calls * profile.tokens_out_per_call)
    return Estimate(
        kind="chat",
        label=setting.label,
        cases=cases,
        calls=calls,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        typical_usd=price.cost_usd(tokens_in, tokens_out),
        worst_case_usd=cases * worst_case_chat_case_usd(setting, price),
        placeholder_prices=price.placeholder,
    )


def worst_case_judge_case_usd(price: Price, prompt_tokens: int) -> float:
    """A judged case: one call, plus one re-judge if borderline (EVAL-09)."""
    return 2 * price.cost_usd(prompt_tokens, JUDGE_MAX_OUTPUT_TOKENS)


def estimate_judge(judge_model: str, prompt_tokens: Sequence[int], prices: PriceTable) -> Estimate:
    """``prompt_tokens`` is the estimated prompt size of each case to judge."""
    price = prices.price(judge_model)
    profile = TYPICAL["judge"]
    calls = len(prompt_tokens) * profile.calls_per_case
    tokens_in = round(sum(prompt_tokens) * profile.calls_per_case)
    tokens_out = round(calls * profile.tokens_out_per_call)
    return Estimate(
        kind="judge",
        label=judge_model,
        cases=len(prompt_tokens),
        calls=calls,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        typical_usd=price.cost_usd(tokens_in, tokens_out),
        worst_case_usd=sum(worst_case_judge_case_usd(price, t) for t in prompt_tokens),
        placeholder_prices=price.placeholder,
    )


def approx_tokens(text: str) -> int:
    """A deliberately high token estimate for a prompt (about 2.5 characters a token, so Hebrew
    and JSON are not underestimated)."""
    return max(1, round(len(text) / 2.5))


# --- Ledger -----------------------------------------------------------------------------------


class CapExceeded(Exception):
    """The run cannot start: the ledger's spend plus the estimate would pass the cap."""


def _empty_ledger() -> dict[str, Any]:
    return {"ledger_version": LEDGER_VERSION, "entries": []}


def read_ledger(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_ledger()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise ValueError(f"{path} is not a spend ledger")
    return data


def write_json_atomic(path: Path, payload: object) -> None:
    """Write through a temporary file so a crash never leaves half a ledger or record. Every text
    passes ``redact`` first."""
    text = redact(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def ledger_spent_usd(ledger: Mapping[str, Any], *, exclude_run: str | None = None) -> float:
    return sum(
        float(e.get("actual_usd", 0.0))
        for e in ledger["entries"]
        if exclude_run is None or e.get("run_id") != exclude_run
    )


class SpendGuard:
    """The cap for one run. ``allow_next(worst)`` says whether the next case may start;
    ``record(cost)`` adds a finished case's actual cost and saves the ledger at once, so an
    interrupted run still leaves its spend recorded."""

    def __init__(
        self,
        *,
        ledger_path: Path,
        cap_usd: float,
        run_id: str,
        kind: str,
        label: str,
        estimate: Estimate,
    ) -> None:
        if cap_usd <= 0:
            raise ValueError("the cap must be positive")
        self.ledger_path = ledger_path
        self.cap_usd = cap_usd
        self.run_id = run_id
        ledger = read_ledger(ledger_path)
        if any(e.get("run_id") == run_id for e in ledger["entries"]):
            raise ValueError(f"run id {run_id} is already in the ledger")
        self.spent_before = ledger_spent_usd(ledger)
        self.actual_usd = 0.0
        self.cases_done = 0
        self.stopped_at_cap = False
        self.entry: dict[str, Any] = {
            "run_id": run_id,
            "kind": kind,
            "label": label,
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "cap_usd": cap_usd,
            "spent_before_usd": round(self.spent_before, 6),
            "estimate_usd": round(estimate.typical_usd, 6),
            "worst_case_usd": round(estimate.worst_case_usd, 6),
            "placeholder_prices": estimate.placeholder_prices,
            "actual_usd": 0.0,
            "cases_done": 0,
            "status": "running",
        }

    @property
    def remaining_usd(self) -> float:
        return self.cap_usd - self.spent_before - self.actual_usd

    def check_start(self, estimate: Estimate) -> None:
        """Refuse a run whose typical estimate already passes what is left under the cap."""
        if self.spent_before >= self.cap_usd:
            raise CapExceeded(
                f"the ledger already records ${self.spent_before:.4f} of the "
                f"${self.cap_usd:.2f} cap"
            )
        if self.spent_before + estimate.typical_usd > self.cap_usd:
            raise CapExceeded(
                f"estimate ${estimate.typical_usd:.4f} plus ${self.spent_before:.4f} already spent "
                f"passes the ${self.cap_usd:.2f} cap; run fewer cases (--limit)"
            )

    def open(self) -> None:
        self._save()

    def allow_next(self, worst_case_usd: float) -> bool:
        if self.spent_before + self.actual_usd + worst_case_usd > self.cap_usd:
            self.stopped_at_cap = True
            return False
        return True

    def record(self, cost_usd: float) -> None:
        self.actual_usd += max(0.0, cost_usd)
        self.cases_done += 1
        self._save()

    def finish(self, status: str | None = None) -> dict[str, Any]:
        self.entry["status"] = status or ("stopped_at_cap" if self.stopped_at_cap else "complete")
        self.entry["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        self._save()
        return dict(self.entry)

    def _save(self) -> None:
        self.entry["actual_usd"] = round(self.actual_usd, 6)
        self.entry["cases_done"] = self.cases_done
        ledger = read_ledger(self.ledger_path)
        entries = [e for e in ledger["entries"] if e.get("run_id") != self.run_id]
        entries.append(self.entry)
        ledger["entries"] = entries
        ledger["total_actual_usd"] = round(ledger_spent_usd(ledger), 6)
        write_json_atomic(self.ledger_path, ledger)
