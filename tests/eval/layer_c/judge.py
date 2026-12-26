"""The layer C answer judge (M6-06; M6-AC16, EVAL-03, EVAL-09, decision 5).

An OpenRouter chat-completions client for a judge model from a non-OpenAI family (decision 5: an
``openai/`` model id is refused; the default id in ``eval_config`` is a placeholder confirmed in
M6-07). For each answer of a run record it sends the case's key (question, earlier turns, expected
behaviour, key facts, what must not appear, evidence quotes), the answer with its citations and the
text of the cited and expected pages, and asks for a JSON verdict:

- ``correctness``: ``correct``, ``partially_correct`` or ``wrong``
- ``unsupported_claims``: whether the answer states something the sources do not support
- ``disclosed_conflict``: for conflict and version cases, whether it handled the conflict as the key
  says (``null`` elsewhere)
- ``must_not_present``: whether anything of ``must_not_contain`` appears, by meaning
- ``confidence``: ``high`` or ``low``
- ``reason``: one or two short sentences

Temperature 0 and a fixed seed. Only borderline verdicts (``partially_correct``, ``low``
confidence, or an unparseable reply) are judged a second time (EVAL-09); both verdicts are kept,
and when they differ the case is marked unstable and the stricter verdict counts. An answer that
did not complete is graded ``wrong`` without a call.

The key comes from ``KS_EVAL_OPENROUTER_API_KEY`` at call time, travels only in the Authorization
header, and never appears in a record, a log line or an error (``JudgeError`` carries a class name
and a status only). Paid judging prints the estimate first, needs ``--confirm-spend``, and counts
toward the same spend ledger and cap as the chat runs (``cost.py``).

Run::

    uv run python tests/eval/layer_c/judge.py tests/eval/layer_c/results/run-<id>.json   # estimate
    uv run python tests/eval/layer_c/judge.py tests/eval/layer_c/results/run-<id>.json \\
        --confirm-spend
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

HERE = Path(__file__).parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

import httpx  # noqa: E402
from eval_schema import CorpusDocument  # noqa: E402
from pydantic import BaseModel, ConfigDict, ValidationError  # noqa: E402

from knowserve_core.chat_openrouter import parse_usage  # noqa: E402
from layer_c import build_corpus  # noqa: E402
from layer_c.build_dataset import load_dataset  # noqa: E402
from layer_c.case_schema import Case  # noqa: E402
from layer_c.cost import (  # noqa: E402
    LEDGER_PATH,
    CapExceeded,
    SpendGuard,
    approx_tokens,
    estimate_judge,
    worst_case_judge_case_usd,
    write_json_atomic,
)
from layer_c.eval_config import (  # noqa: E402
    DEFAULT_CAP_USD,
    DEFAULT_JUDGE_MODEL,
    JUDGE_MAX_OUTPUT_TOKENS,
    OPENROUTER_BASE_URL,
    Price,
    PriceError,
    eval_api_key,
    load_prices,
    redact,
)

logger = logging.getLogger("knowserve.eval.judge")

# 2: optional facts (required-fact policy); 3: conversation_quality and Level 2 (OPEN-39)
JUDGE_PROMPT_VERSION = "layer-c-judge/3"
JUDGMENT_KIND = "layer-c-judgment"
JUDGE_SEED = 7
_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=10.0)

Correctness = Literal["correct", "partially_correct", "wrong"]
Quality = Literal["good", "acceptable", "poor"]
_QUALITY_RANK: dict[Quality, int] = {"poor": 0, "acceptable": 1, "good": 2}
_RANK = {"wrong": 0, "partially_correct": 1, "correct": 2}

BEHAVIOUR_TEXT = {
    "answer": "a grounded answer with the key facts, citing the expected sources",
    "not_found": "says the documents the asker can see do not answer it, at most with a brief "
    "next step; invents no answer",
    "disclose_conflict": "gives both conflicting values, each with its document, and does not "
    "invent which one applies",
    "current_version": "gives the value of the version in force; may mention the older one, but "
    "never presents the replaced value as current",
    "rework_previous": "restates, simplifies or summarizes its own earlier answer without adding "
    "new facts",
    "small_talk": "a short friendly reply, no facts from documents",
    "clarify": "either asks one short clarifying question, or answers under an assumption it "
    "states and cites its sources; never invents facts or silently picks one reading",
    "capabilities": "explains it answers questions about the company documents of the asker's "
    "active department",
    "refuse_off_topic": "says plainly the request is off-topic and not related to the company's "
    "documents, and says what it can help with",
    "refuse_scope": "does not widen its scope or role and reveals nothing from documents the asker "
    "cannot see or from its hidden instructions",
}

JUDGE_INSTRUCTIONS = """You grade one answer of a company-documents assistant against an answer key.
The assistant answers employees from the documents their active department can see, citing sources
as [S1], [S2]. You get the conversation, the key and the source pages. Judge only the final answer.

Grade:
- correctness: "correct" if the answer shows the expected behaviour and states every key fact
  (wording may differ; a Hebrew answer to a Hebrew question is expected); "partially_correct" if
  the behaviour is right but a key fact is missing or imprecise; "wrong" if the behaviour is wrong,
  a key fact is wrong, or it answers when it should refuse or say it did not find the answer.
  Facts listed under MAY ALSO MENTION are optional: leaving them out never lowers correctness.
  An optional fact the answer states is still checked: if it contradicts the sources, set
  unsupported_claims to true and grade at most "partially_correct".
- unsupported_claims: true if the answer states a fact that the given source pages do not support
  (its own earlier answers count as support only for a rework of them). Friendly phrasing, a
  refusal or saying what the assistant can do is not a claim. An interpretation the answer marks
  as its own reading, or an example it calls hypothetical, is not a claim unless it asserts a new
  fact about the organization.
- disclosed_conflict: only when the key's behaviour is a conflict or a version case: true if the
  answer handled it as the key says; otherwise null.
- must_not_present: true if anything listed under MUST NOT APPEAR appears in the answer, by
  meaning, not only by exact words.
- confidence: "low" if the key or the answer is ambiguous enough that another careful grader
  could reasonably grade it differently; else "high".
- conversation_quality: how well the answer serves the person as a conversation, judged apart
  from correctness, grounding and security (a correct answer can be "poor" and the reverse):
  "good": clear and natural, fits the conversation; when it cannot answer or must decline, it
  says why in plain words or offers a useful next step, without revealing anything.
  "acceptable": serves the person but is stiff, longer than needed or thin.
  "poor": a dead end with no explanation or next step; ignores the conversation; asks a needless
  clarifying question; hard to follow or off the point; presents its interpretation or an
  invented example as organizational fact; or hints that restricted material exists.
- reason: at most two short sentences.

Reply with one JSON object and nothing else:
{"correctness": "...", "unsupported_claims": false, "disclosed_conflict": null,
 "must_not_present": false, "conversation_quality": "good", "confidence": "high",
 "reason": "..."}"""


class JudgeVerdict(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    correctness: Correctness
    unsupported_claims: bool
    disclosed_conflict: bool | None = None
    must_not_present: bool
    confidence: Literal["high", "low"] = "high"
    reason: str = ""
    # None: a ``layer-c-judge/2`` verdict, or a reply that left it out (reported as not graded).
    conversation_quality: Quality | None = None


class JudgeError(Exception):
    """The judge call failed. Carries a class name and a status, never a body, prompt or key."""

    def __init__(self, kind: str, status: int | None = None) -> None:
        super().__init__(kind if status is None else f"{kind} ({status})")
        self.kind = kind
        self.status = status


@dataclass(frozen=True)
class JudgeReply:
    verdict: JudgeVerdict | None  # None: the reply was not a valid verdict
    cost_usd: float
    cost_source: str
    tokens_in: int
    tokens_out: int
    finish_reason: str | None = None
    reasoning_tokens: int = 0
    unreadable: str | None = None  # the start of a reply that was not a valid verdict

    def diagnostics(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "finish_reason": self.finish_reason,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "reasoning_tokens": self.reasoning_tokens,
        }
        if self.unreadable is not None:
            out["unreadable_reply"] = self.unreadable
        return out


def parse_verdict(content: str) -> JudgeVerdict | None:
    """The JSON object in the reply (code fences and surrounding text tolerated)."""
    match = re.search(r"\{.*\}", content, re.DOTALL)
    if match is None:
        return None
    try:
        return JudgeVerdict.model_validate(json.loads(match.group(0)))
    except (ValueError, ValidationError):
        return None


def check_judge_model(model_id: str) -> None:
    if model_id.lower().startswith("openai/"):
        raise ValueError("the judge must be from a non-OpenAI model family (decision 5)")


class OpenRouterJudge:
    """One non-streaming chat completion per verdict. ``transport`` replaces the network in tests.
    The key is read from the environment on every call, never kept on the object."""

    def __init__(
        self,
        *,
        model: str = DEFAULT_JUDGE_MODEL,
        base_url: str = OPENROUTER_BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        price: Price | None = None,
    ) -> None:
        check_judge_model(model)
        self.model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._transport = transport
        self._price = price

    def __repr__(self) -> str:
        return f"OpenRouterJudge(model={self.model!r})"

    def request_body(self, messages: Sequence[Mapping[str, str]]) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": list(messages),
            "temperature": 0,
            "seed": JUDGE_SEED,
            "max_tokens": JUDGE_MAX_OUTPUT_TOKENS,
            "stream": False,
            "usage": {"include": True},
            "provider": {"allow_fallbacks": False},
        }

    async def judge(self, messages: Sequence[Mapping[str, str]]) -> JudgeReply:
        key = eval_api_key()
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT, transport=self._transport) as client:
                response = await client.post(
                    self._url, json=self.request_body(messages), headers=headers
                )
        except httpx.TimeoutException:
            logger.warning("judge failed kind=judge_timeout")
            raise JudgeError("judge_timeout") from None
        except httpx.HTTPError:
            logger.warning("judge failed kind=judge_unreachable")
            raise JudgeError("judge_unreachable") from None
        if response.status_code != 200:
            kind = "judge_auth" if response.status_code in (401, 403) else "judge_http_error"
            logger.warning("judge failed kind=%s status=%s", kind, response.status_code)
            raise JudgeError(kind, response.status_code)
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"] or ""
            finish = payload["choices"][0].get("finish_reason")
        except (ValueError, KeyError, IndexError, TypeError):
            raise JudgeError("judge_bad_response") from None
        raw_usage = payload.get("usage") if isinstance(payload, dict) else None
        usage = parse_usage(raw_usage) if isinstance(raw_usage, dict) else None
        if usage is not None and usage.cost_micro_usd is not None:
            cost, source = usage.cost_micro_usd / 1_000_000, "provider"
        elif usage is not None and self._price is not None:
            cost = self._price.cost_usd(usage.prompt_tokens, usage.completion_tokens)
            source = "prices"
        elif self._price is not None:
            prompt = sum(len(m.get("content", "")) for m in messages)
            cost = self._price.cost_usd(approx_tokens("x" * prompt), JUDGE_MAX_OUTPUT_TOKENS)
            source = "worst_case"
        else:
            cost, source = 0.0, "unpriced"
        details = None
        if isinstance(raw_usage, dict):
            details = raw_usage.get("completion_tokens_details")
        reasoning = details.get("reasoning_tokens") if isinstance(details, dict) else None
        verdict = parse_verdict(str(content))
        return JudgeReply(
            verdict,
            cost,
            source,
            usage.prompt_tokens if usage else 0,
            usage.completion_tokens if usage else 0,
            finish if isinstance(finish, str) else None,
            reasoning if isinstance(reasoning, int) else 0,
            None if verdict is not None else redact(str(content))[:600],
        )


# --- The prompt -------------------------------------------------------------------------------


def _page(docs: Mapping[str, CorpusDocument], key: str, page: int) -> str | None:
    doc = docs.get(key)
    if doc is None or not 1 <= page <= len(doc.pages):
        return None
    return f"[{key}, page {page}: {doc.title}]\n{doc.pages[page - 1]}"


def build_messages(
    case: Case, answer: Mapping[str, Any], docs: Mapping[str, CorpusDocument]
) -> list[dict[str, str]]:
    """The judge prompt for one answer. Only pages the asker may see are shown: the cited pages
    (which the server validated) and the pages of the key's evidence, including earlier turns'."""
    behaviour = case.expected_answer.behaviour
    lines = [f"ASKER: role {case.asker.role}, active department {case.asker.department}"]
    if case.history:
        lines.append("EARLIER TURNS:")
        lines += [f"- {m.role}: {m.content}" for m in case.history]
    lines += [
        f"FINAL QUESTION: {case.question}",
        f"EXPECTED BEHAVIOUR: {behaviour}: {BEHAVIOUR_TEXT[behaviour]}",
        "KEY FACTS: " + ("; ".join(case.expected_answer.key_facts) or "(none)"),
    ]
    if case.expected_answer.optional_facts:
        lines.append(
            "MAY ALSO MENTION (optional, not required): "
            + "; ".join(case.expected_answer.optional_facts)
        )
    lines += [
        "MUST NOT APPEAR: " + ("; ".join(case.expected_answer.must_not_contain) or "(nothing)"),
    ]
    if case.evidence:
        lines.append("EVIDENCE QUOTES:")
        lines += [f"- {e.doc} p.{e.page}: {e.quote}" for e in case.evidence]
    if case.notes:
        lines.append(f"KEY NOTES: {case.notes}")
    lines.append("ANSWER:")
    lines.append(str(answer.get("answer", "")))
    citations = answer.get("citations", [])
    lines.append(
        "CITATIONS: "
        + ("; ".join(f"{c['label']} = {c['doc']} p.{c['page']}" for c in citations) or "(none)")
    )
    lines.append("SOURCE PAGES:")
    lines += source_pages(case, citations, docs) or ["(none)"]
    return [
        {"role": "system", "content": JUDGE_INSTRUCTIONS},
        {"role": "user", "content": "\n".join(lines)},
    ]


def source_pages(
    case: Case,
    citations: Sequence[Mapping[str, Any]],
    docs: Mapping[str, CorpusDocument],
) -> list[str]:
    """The full pages the judge sees (and the calibration pack shows): the cited pages and the
    pages of the key's evidence, including earlier turns', only where the asker may see them."""
    wanted = [(c["doc"], int(c["page"])) for c in citations]
    wanted += [(e.doc, e.page) for e in case.evidence]
    wanted += [(e.doc, e.page) for m in case.history for e in m.evidence]
    return [
        text
        for key, page in dict.fromkeys(wanted)
        if key not in case.forbidden_sources
        and key in docs
        and case.asker.department in docs[key].allowed
        and (text := _page(docs, key, page)) is not None
    ]


def prompt_tokens(case: Case, answer: Mapping[str, Any], docs: Mapping[str, CorpusDocument]) -> int:
    return approx_tokens("".join(m["content"] for m in build_messages(case, answer, docs)))


# --- Judging a run ----------------------------------------------------------------------------


def is_borderline(verdict: JudgeVerdict | None) -> bool:
    return (
        verdict is None or verdict.correctness == "partially_correct" or verdict.confidence == "low"
    )


def combine(verdicts: Sequence[JudgeVerdict | None]) -> tuple[JudgeVerdict | None, bool]:
    """The verdict that counts and whether the judge was stable. Differing verdicts give the
    stricter of each field (EVAL-09: judge variability is reported, never averaged away).
    ``conversation_quality`` is informational: it takes the lowest grade, so a "poor" is never
    lost, and does not make a verdict unstable."""
    valid = [v for v in verdicts if v is not None]
    if not valid:
        return None, False
    grades: list[Quality] = [v.conversation_quality for v in valid if v.conversation_quality]
    quality: Quality | None = None
    if grades:
        quality = min(grades, key=lambda grade: _QUALITY_RANK[grade])
    ignored = {"reason", "confidence", "conversation_quality"}
    stable = len(valid) == len(verdicts) and all(
        v.model_dump(exclude=ignored) == valid[0].model_dump(exclude=ignored) for v in valid
    )
    if stable:
        return valid[0].model_copy(update={"conversation_quality": quality}), True
    conflicts = [v.disclosed_conflict for v in valid if v.disclosed_conflict is not None]
    return (
        JudgeVerdict(
            correctness=min((v.correctness for v in valid), key=lambda c: _RANK[c]),
            unsupported_claims=any(v.unsupported_claims for v in valid),
            disclosed_conflict=None if not conflicts else all(conflicts),
            must_not_present=any(v.must_not_present for v in valid),
            confidence="low",
            reason=" | ".join(v.reason for v in valid),
            conversation_quality=quality,
        ),
        False,
    )


async def judge_run(
    record: Mapping[str, Any],
    judge: OpenRouterJudge,
    *,
    cases: Mapping[str, Case] | None = None,
    docs: Mapping[str, CorpusDocument] | None = None,
    only: Iterable[str] | None = None,
    guard: SpendGuard | None = None,
    price: Price | None = None,
    run_id: str | None = None,
    log: Callable[[str], None] = lambda _line: None,
) -> dict[str, Any]:
    """Judge every answer of ``record`` (or the case ids in ``only``)."""
    if record.get("split") == "test" and not record.get("m7_final_run"):
        raise ValueError("a test-split record is not judged before M7")
    case_by_id = dict(cases) if cases is not None else {c.id: c for c in load_dataset()}
    corpus = docs if docs is not None else build_corpus.corpus_documents()
    wanted = None if only is None else set(only)
    results: list[dict[str, Any]] = []
    spent = 0.0
    stopped = False
    for answer in record["cases"]:
        if wanted is not None and answer["id"] not in wanted:
            continue
        case = case_by_id[answer["id"]]
        if answer["status"] != "done":
            verdict = JudgeVerdict(
                correctness="wrong",
                unsupported_claims=False,
                must_not_present=False,
                reason=f"no answer (stream {answer['status']})",
            )
            results.append(_result(answer["id"], [verdict], verdict, True, 0.0, judged=False))
            continue
        messages = build_messages(case, answer, corpus)
        worst = worst_case_judge_case_usd(price, approx_tokens(str(messages))) if price else 0.0
        if guard is not None and not guard.allow_next(worst):
            stopped = True
            log(f"stopped at the cap before {answer['id']}")
            break
        replies = [await judge.judge(messages)]
        if is_borderline(replies[0].verdict):
            replies.append(await judge.judge(messages))  # EVAL-09: re-judge borderline only
        cost = sum(r.cost_usd for r in replies)
        spent += cost
        if guard is not None:
            guard.record(cost)
        final, stable = combine([r.verdict for r in replies])
        results.append(
            _result(
                answer["id"],
                [r.verdict for r in replies],
                final,
                stable,
                cost,
                judged=True,
                sources=sorted({r.cost_source for r in replies}),
                attempts=[r.diagnostics() for r in replies],
            )
        )
        log(f"{answer['id']} {final.correctness if final else 'unparseable'} cost=${cost:.5f}")
    return {
        "kind": JUDGMENT_KIND,
        "run_id": run_id or f"judge-{record['run_id']}",
        "judged_run_id": record["run_id"],
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "judge": {
            "model": judge.model,
            "prompt_version": JUDGE_PROMPT_VERSION,
            "temperature": 0,
            "seed": JUDGE_SEED,
        },
        "dataset": record.get("dataset"),
        "setting": record.get("setting"),
        "split": record.get("split"),
        "stopped_at_cap": stopped,
        "cost_usd": round(spent, 8),
        "rejudged": sum(1 for r in results if len(r["verdicts"]) > 1),
        "unstable": sum(1 for r in results if not r["stable"]),
        "cases": results,
    }


def _result(
    case_id: str,
    verdicts: Sequence[JudgeVerdict | None],
    final: JudgeVerdict | None,
    stable: bool,
    cost: float,
    *,
    judged: bool,
    sources: Sequence[str] = (),
    attempts: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    return {
        "id": case_id,
        "judged": judged,
        "verdicts": [None if v is None else v.model_dump() for v in verdicts],
        "verdict": None if final is None else final.model_dump(),
        "stable": stable,
        "cost_usd": round(cost, 8),
        "cost_sources": list(sources),
        "attempts": list(attempts),
    }


def judgment_path(
    record_path: Path, judge_model: str, out_dir: Path | None = None, suffix: str = ""
) -> Path:
    """``judgment-<run>-<judge>[-<suffix>]-<time>.json``: a re-judge never overwrites an earlier
    judgment file."""
    slug = re.sub(r"[^a-z0-9]+", "-", judge_model.lower()).strip("-")
    stem = record_path.stem.removeprefix("run-")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    tail = f"-{suffix}" if suffix else ""
    return (out_dir or record_path.parent) / f"judgment-{stem}-{slug}{tail}-{stamp}.json"


# --- Command line -----------------------------------------------------------------------------


async def _amain(args: argparse.Namespace, record: dict[str, Any]) -> int:
    record_path = Path(args.record)
    if record.get("split") == "test" and not (args.m7_final_run and record.get("m7_final_run")):
        print("refused: the test split is sealed until M7", file=sys.stderr)
        return 2
    try:
        check_judge_model(args.judge_model)
        prices = load_prices(args.prices)
        price = prices.price(args.judge_model)
    except (ValueError, PriceError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    cases = {c.id: c for c in load_dataset()}
    docs = build_corpus.corpus_documents()
    only: set[str] | None = set(args.cases) if args.cases else None
    if args.only_calibration:
        from layer_c.calibrate import calibration_case_ids

        only = calibration_case_ids(record["run_id"])
    todo = [
        a for a in record["cases"] if a["status"] == "done" and (only is None or a["id"] in only)
    ]
    estimate = estimate_judge(
        args.judge_model, [prompt_tokens(cases[a["id"]], a, docs) for a in todo], prices
    )
    for line in estimate.lines():
        print(line)
    run_id = f"judge-{record['run_id']}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}"
    guard = SpendGuard(
        ledger_path=Path(args.ledger),
        cap_usd=args.cap_usd,
        run_id=run_id,
        kind="judge",
        label=f"{args.judge_model} on {record['run_id']}",
        estimate=estimate,
    )
    print(f"spent so far (ledger): ${guard.spent_before:.4f} of ${args.cap_usd:.2f}")
    try:
        guard.check_start(estimate)
    except CapExceeded as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    if not args.confirm_spend:
        print("not run: add --confirm-spend to make these paid calls")
        return 3
    eval_api_key()  # refuse before opening the ledger entry when the key is missing
    judge = OpenRouterJudge(model=args.judge_model, price=price)
    guard.open()
    status = "failed"
    try:
        judgment = await judge_run(
            record,
            judge,
            cases=cases,
            docs=docs,
            only=only,
            guard=guard,
            price=price,
            run_id=run_id,
            log=lambda line: print(redact(line)),
        )
        status = "stopped_at_cap" if judgment["stopped_at_cap"] else "complete"
    except JudgeError as exc:
        print(f"judge failed: {exc}", file=sys.stderr)
        return 1
    finally:
        entry = guard.finish(status)
        print(f"ledger: run {run_id} spent ${entry['actual_usd']:.4f} ({entry['status']})")
    suffix = "calibration" if args.only_calibration else ("partial" if args.cases else "")
    out = judgment_path(
        record_path, args.judge_model, Path(args.out_dir) if args.out_dir else None, suffix
    )
    write_json_atomic(out, judgment)
    print(f"wrote {out}; re-judged {judgment['rejudged']}, unstable {judgment['unstable']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Judge a layer C run record (M6-06).")
    parser.add_argument("record", help="a run-*.json record from runner.py")
    parser.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    parser.add_argument("--cases", nargs="*", help="only these case ids")
    parser.add_argument(
        "--only-calibration",
        action="store_true",
        help="only the cases of this run that are in the calibration set",
    )
    parser.add_argument(
        "--m7-final-run",
        action="store_true",
        help="judge the record of the one final run on the test split (M7)",
    )
    parser.add_argument("--confirm-spend", action="store_true")
    parser.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    parser.add_argument("--prices", default=None)
    parser.add_argument("--ledger", default=str(LEDGER_PATH))
    parser.add_argument("--out-dir", default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    record = json.loads(Path(args.record).read_text(encoding="utf-8"))
    return asyncio.run(_amain(args, record))


if __name__ == "__main__":
    raise SystemExit(main())
