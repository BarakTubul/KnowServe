# ADR 0013: M4 chat model

Status: accepted by the Owner on 2026-11-20 (Q1 and follow-up 1), reviewed at CP1. Written in M4-00b.

## Context
M4 needs one chat model through OpenRouter (CHAT-16). The Owner chose a cost-efficient OpenAI mini-tier model and ruled out a multi-model benchmark inside M4. The choice rests on a read-only comparison made on 2026-11-20 from OpenRouter's public model list and documentation, with no key and no model call. That research is reused here and not repeated.

## Decision
- **Model:** `openai/gpt-6-luna` through OpenRouter (`KS_CHAT_MODEL`).
- **Reasoning effort:** `none`, sent as the `reasoning_effort` parameter (`KS_CHAT_REASONING_EFFORT`). OpenRouter's GPT-6 guide accepts `none`, and the listing says the model has no `temperature` parameter, so the client sends none.
- **Output limit:** 700 tokens to start (`KS_CHAT_MAX_OUTPUT_TOKENS`).
- **No automatic fallback.** There is no fallback to another model or another provider route chosen by the code. If this model or the integration fails a check, the evidence goes to the Owner and the model changes only with the Owner's approval (CHAT-16). No request field selects a model.

## Why this model
It has the lowest price in the listed OpenAI mini tier, a context window of 1,048,576 tokens against the roughly 4,500 a request uses, and with effort `none` it adds no hidden reasoning time before the first token and no reasoning tokens against the 700-token cap. The prices below are per million tokens, input and output, as listed on 2026-11-20.

| Model id | Input | Output | Context |
|---|---|---|---|
| `openai/gpt-6-luna` (chosen) | 0.10 USD | 0.50 USD | 1,048,576 |
| `openai/gpt-4o-mini` | 0.15 USD | 0.60 USD | 128,000 |
| `openai/gpt-5-mini` | 0.25 USD | 2.00 USD | 400,000 |
| `openai/gpt-4.1-mini` | 0.40 USD | 1.60 USD | 1,047,576 |
| `openai/gpt-5.4-mini` | 0.75 USD | 4.50 USD | 400,000 |

At about 3,600 tokens in and 350 out, one answer costs about 0.00054 USD. The price keys `KS_CHAT_PRICE_INPUT_USD_PER_MTOK` and `KS_CHAT_PRICE_OUTPUT_USD_PER_MTOK` start at 0.10 and 0.50.

## Verified and not verified
Verified from public documentation on 2026-11-20: the price and context above, usage and cost reported in every response, and support for the reasoning-effort parameter. `llama-index-llms-openrouter` 0.7.0 documents `stream_chat`, `stream_complete`, `max_tokens` and `context_window`.

Not verified, and checked in M4 before activation (M4-AC34): streaming for this id through the chosen integration, upstream cancellation, usage and reasoning-token reporting in the final record, the effort parameter reaching the provider, citation labels on real output, and the compatibility of the LlamaIndex integration (plan F17). OpenRouter lists provider routes at different prices, so the price keys must match the route actually used, and the reported cost is the check.

## What M4 checks on this model
Function, security, streaming, cancellation, citations, usage and cost: M4-AC16 (injection cases, opt-in real run), M4-AC21 (cost per answer on at least ten real questions) and M4-AC34 (the integration checks). The checks use fakes in CI, plus one recorded real run by the Owner on pennies of spend. M4-01 adds no key and makes no paid call.

## Deferred
The broader comparison against other models, and any upgrade, belong to M6 and are not done in M4. A later model change is a material change under the benchmark policy (`docs/cross-cutting/evaluation.md`) and needs the Owner's approval. Ids and prices change, so the price keys are rechecked against the listing on the day of the cost measurement.

## Consequences
`build_chat_model` builds the OpenRouter client in M4-03b, with a thin fallback to LlamaIndex's OpenAI-compatible class pointed at the OpenRouter base URL if the dedicated integration cannot cancel, report usage or pass the effort. The model id stays the same either way. The fake model is refused in production.
