# ADR 0014: M4 retrieval parameters and the threshold benchmark

Status: **draft, open exit gate (M4-EX7).** The values below are provisional. M4 cannot be marked complete until this record holds the evidence-based threshold and the Owner has approved it. This text is a draft and is not approved. If the benchmark or the Owner's sample review is delayed, implementation continues and M4 stays incomplete. Nothing waives this record, and an unverified threshold is never treated as final.

## Context
The Owner approved starting values on 2026-11-20 (Q2) and asked for a threshold benchmark on a representative, verified set before the value is fixed. The seeded documents are placeholder prose and are not used to tune anything (Q5).

## Provisional values (not final)
| Parameter | Provisional value | Setting |
|---|---|---|
| `top_k` | 5 | `KS_RETRIEVAL_TOP_K` |
| Similarity threshold (cosine) | **0.30, provisional** | `KS_RETRIEVAL_MIN_SIMILARITY` |
| Chunk size and overlap | 512 and 64 tokens | `KS_CHUNK_SIZE_TOKENS`, `KS_CHUNK_OVERLAP_TOKENS` |
| Question length | 2,000 characters | `KS_CHAT_MAX_QUESTION_CHARS` |
| History | 6 messages | `KS_CHAT_HISTORY_MESSAGES` |
| Answer length | 700 tokens | `KS_CHAT_MAX_OUTPUT_TOKENS` |

Every document and test that names 0.30 says it is provisional.

## Method (fixed in M4-06b and M4-06c)
- A representative set of about 8 to 10 fictional organizational documents and about 60 to 80 questions, answerable and unanswerable, ingested through the real chunker with real embeddings into a local database.
- Ground truth in three steps: Claude Code checks every question against a quoted evidence span, an independent reviewer checks the difficult and ambiguous cases, and the Owner reviews a representative sample. Material errors expand the verification before the baseline is accepted.
- The runner sweeps the threshold from 0.15 to 0.50 in steps of 0.05 (a superset of the range the plan named) with `top_k` fixed at 5. It reports each metric on its own, labelled primary or diagnostic. There is no combined score.
- A mixed chunk-size comparison (256, 512, 768 and one mixed index) reports the same metrics and context tokens per answer (M4-AC32).
- The first versioned baseline stores the dataset hash, corpus hash, embedding model, chunk settings, `top_k`, threshold and results. The comparison tool reports deltas against it (benchmark policy in `docs/cross-cutting/evaluation.md`).
- A small real-model answer sample, reviewed by a human, shows how the model behaves at the candidate thresholds (`tests/eval/layer_b/answer_eval.py`). No automated judge scores meaning.

## Criteria for choosing the threshold
The benchmark does not select a threshold and no formula picks one. The Owner chooses, reading the sweep metric by metric:
1. Recall@5 and Context Coverage are the primary metrics and are read first.
2. Unanswerable With Chunks, Context Tokens and the behaviour of the real model are read as context: how often an unanswerable question still reaches the model, what the context costs, and what the model does with it.
3. Precision@5, MRR, Document Recall@5 and Duplicate Share are diagnostic.
4. Any forbidden-source retrieval is a hard failure whatever the threshold and is never traded against a metric.

0.30 stays provisional until the preconditions below hold. The sweep range of 0.15 to 0.50 stays unless the evidence shows a reason to move it, and that reason is reported to the Owner, not applied.

## Preconditions for accepting a value
All four are needed before this record can be marked accepted:
- The ground truth is reviewed: the independent reviewer's check and the Owner's sample (`docs/milestones/M4/benchmark-review-sheet.md`), with any material error resolved.
- The real-embedding benchmark has run and its evidence is stored (the Owner runs it with their key).
- A verified baseline file exists for the dataset and corpus hashes used.
- The Owner approves the threshold explicitly, with the date.

## Result
Not yet available. To fill in, after the benchmark runs: the sweep table, the reasons for the value the Owner chooses, the baseline file name, the Owner's sample review and the Owner's approval with its date. M4-EX7 stays open until then.

## Consequences
Until this record is accepted, production may run chat in `admin_only` for the deployed check, but the Owner's move to `enabled` waits for it (plan section 15). The final optimization of these values is M6.
