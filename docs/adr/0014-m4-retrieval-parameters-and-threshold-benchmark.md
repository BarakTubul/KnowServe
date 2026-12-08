# ADR 0014: M4 retrieval parameters and the threshold benchmark

Status: **accepted by the Owner on 2026-12-08** (M4-EX7, M4-AC31, OPEN-03 for M4). The threshold is 0.30 for M4. It was chosen by the Owner from the real-embedding sweep, for the reason recorded below, and it is **not claimed to be optimal**. `baseline-v1.json` is accepted as the first verified baseline. The final optimization of these values is M6 (OPEN-03, M6-00).

## Context
The Owner approved starting values on 2026-11-20 (Q2) and asked for a threshold benchmark on a representative, verified set before the value is fixed. The seeded documents are placeholder prose and are not used to tune anything (Q5).

## Values for M4
| Parameter | Value | Setting |
|---|---|---|
| `top_k` | 5 | `KS_RETRIEVAL_TOP_K` |
| Similarity threshold (cosine) | **0.30** (Owner-approved for M4, not claimed optimal) | `KS_RETRIEVAL_MIN_SIMILARITY` |
| Chunk size and overlap | 512 and 64 tokens | `KS_CHUNK_SIZE_TOKENS`, `KS_CHUNK_OVERLAP_TOKENS` |
| Question length | 2,000 characters | `KS_CHAT_MAX_QUESTION_CHARS` |
| History | 6 messages | `KS_CHAT_HISTORY_MESSAGES` |
| Answer length | 700 tokens | `KS_CHAT_MAX_OUTPUT_TOKENS` |

These are the existing defaults, so no configuration changes. The benchmark measured `top_k`, the threshold and the chunk settings. Question length, history and answer length are unchanged starting values and were not benchmarked here.

## Method (fixed in M4-06b and M4-06c)
- A representative set of 11 fictional organizational documents and 68 questions, answerable and unanswerable, ingested through the real chunker with real embeddings (`text-embedding-3-small`, 1536 dimensions) into a local PostgreSQL + pgvector database.
- Ground truth in three steps: Claude Code checks every question against a quoted evidence span, an independent reviewer checks the difficult and ambiguous cases, and the Owner reviews a representative sample. Material errors expand the verification before the baseline is accepted.
- The runner sweeps the threshold from 0.15 to 0.50 in steps of 0.05 (a superset of the range the plan named) with `top_k` fixed at 5. It reports each metric on its own, labelled primary or diagnostic. There is no combined score.
- A mixed chunk-size comparison (256, 512, 768 and one mixed index) reports the same metrics and context tokens per answer (M4-AC32).
- The first versioned baseline stores the dataset hash, corpus hash, embedding model, chunk settings, `top_k`, threshold and results. The comparison tool reports deltas against it (benchmark policy in `docs/cross-cutting/evaluation.md`).
- A small real-model answer sample, reviewed by a human, shows how the model behaves at the candidate threshold (`tests/eval/layer_b/answer_eval.py`). No automated judge scores meaning.

## Criteria for choosing the threshold
The benchmark does not select a threshold and no formula picks one. The Owner chooses, reading the sweep metric by metric:
1. Recall@5 and Context Coverage are the primary metrics and are read first.
2. Unanswerable With Chunks, Context Tokens and the behaviour of the real model are read as context: how often an unanswerable question still reaches the model, what the context costs, and what the model does with it.
3. Precision@5, MRR, Document Recall@5 and Duplicate Share are diagnostic.
4. Any forbidden-source retrieval is a hard failure whatever the threshold and is never traded against a metric.

## Preconditions for accepting a value (all met on 2026-12-08)
| Precondition | Evidence |
|---|---|
| The ground truth is reviewed: the independent reviewer's check and the Owner's sample, with any material error resolved | Step 1: every question, checked by `tests/eval/test_m4_eval_layer_b_corpus.py`. Step 2: all 32 conflicting, unanswerable, cross-document and multi-page questions were checked by an independent reviewer: 30 by the 2026-11-27 blind review, and LB-35 and LB-26 by fresh blind checks on 2026-12-08. Step 3: the Owner accepted a 21-question sample on 2026-12-08, with no rejection and so no material error. Records: `tests/eval/layer_b/layer_b_verification.json` (generated from `review_records.py`), `docs/milestones/M4/benchmark-review-sheet.md`, `docs/milestones/M4/ground-truth-owner-review.md`. |
| The real-embedding benchmark has run and its evidence is stored | Run on 2026-11-27 (`generated_at` 2026-11-27T12:43:53Z), stored as `tests/eval/layer_b/baselines/baseline-v1.json`. |
| A verified baseline file exists for the dataset and corpus hashes used | `baseline-v1.json`: dataset hash `3e896077d618a154ce29f456e515d30c9cdc3367beaeeb0e353a9cc363e94571`, corpus hash `70aebdc0a90e3cf2a828b14366b38ccea77aae6edbf72bfc10551c64a8c6bae7`. These are the hashes the ground truth was verified against, and the dataset did not change after the run. |
| The Owner approves the threshold explicitly, with the date | 2026-12-08, below. |

## Result

### Threshold sweep (uniform 512/64, `top_k` 5, 68 questions, real embeddings)
Recall@5 and Context Coverage are primary. Unanswerable With Chunks (lower is better) and context tokens are read as context. The rest are diagnostic.

| Threshold | Recall@5 | Context Coverage | Unanswerable With Chunks | Context tokens / question | Precision@5 | MRR | Document Recall@5 | Forbidden-source leaks |
|---|---|---|---|---|---|---|---|---|
| 0.15 | 0.989 | 0.989 | 1.000 | 521 | 0.302 | 0.950 | 1.000 | 0 |
| 0.20 | 0.989 | 0.989 | 1.000 | 521 | 0.302 | 0.950 | 1.000 | 0 |
| 0.25 | 0.989 | 0.989 | 1.000 | 486 | 0.309 | 0.950 | 1.000 | 0 |
| **0.30** | **0.989** | **0.989** | **0.929** | **440** | **0.361** | **0.950** | **1.000** | **0** |
| 0.35 | 0.989 | 0.989 | 0.857 | 361 | 0.442 | 0.950 | 1.000 | 0 |
| 0.40 | 0.933 | 0.933 | 0.500 | 252 | 0.542 | 0.928 | 0.944 | 0 |
| 0.45 | 0.848 | 0.848 | 0.429 | 177 | 0.598 | 0.867 | 0.900 | 0 |
| 0.50 | 0.756 | 0.756 | 0.357 | 111 | 0.665 | 0.800 | 0.811 | 0 |

No threshold and no chunk configuration retrieved a forbidden source.

### The Owner's choice and reason
**0.30.** The Owner chose it on 2026-12-08 for its safety margin:
- 0.30 sits 0.10 below the first observed recall drop at 0.40. 0.35 sits only 0.05 below it.
- The set is small: 68 questions over a fictional corpus whose similarity scores may not transfer to real documents.
- The reviewed real-model sample ran at 0.30 and had 6 of 6 correct abstentions. So the extra chunks that reach the model for unanswerable questions at 0.30 did not cause unsupported answers in that sample.

**What the evidence does not show.** 0.30 is not optimal on this set. 0.35 has the same primary metrics (Recall@5 and Context Coverage 0.989). It is better on every context metric: unanswerable questions that still get chunks fall from 0.929 to 0.857, and context tokens from 440 to 361. Its precision is also better (0.442 against 0.361). The Owner accepted that cost for the margin. The question goes back to M6 on a larger set (OPEN-03, M6-00, M6-01).

### Chunk-size comparison (M4-AC32)
| Configuration | Chunks | Mean chunk tokens | Recall@5 at 0.30 | Unanswerable With Chunks at 0.30 | Context tokens at 0.30 | Duplicate Share at 0.30 |
|---|---|---|---|---|---|---|
| uniform 256 | 58 | 94.2 | 0.989 | 0.929 | 403 | 0.133 |
| uniform 512 | 55 | 99.3 | 0.989 | 0.929 | 440 | 0.000 |
| uniform 768 | 55 | 99.3 | 0.989 | 0.929 | 440 | 0.000 |
| mixed (256/512/768 by document) | 56 | 97.6 | 0.989 | 0.929 | 429 | 0.111 |

**Conclusion: on this corpus, chunk size alone does not change retrieval quality, and the comparison is not informative about chunk size.** The chunker is page-bound, and nearly every page is shorter than 256 tokens. So 512 and 768 produce identical chunks, and 256 splits only a few pages (Recall@5 spread across uniform sizes at 0.30: 0.0). The same threshold fits all sizes here. The few smaller chunks of the 256 and mixed indexes raise Duplicate Share without improving recall. No normalization, reranking or reindexing is needed. Keep 512/64. A corpus with longer pages is needed to measure chunk size (M6).

### Known limitation at this value
LB-39 (cross-document) misses `eng-oncall-runbook` p.1 at every threshold. At 0.30 the top 5 are already full without it (`eng-incident-response` p.3 and p.2, runbook p.5, p.4 and p.3), and a threshold only removes chunks. The cause is `top_k` and ranking, not the threshold. In the real-model sample this gave a partial answer. It is deferred to M6-00 as an input to the final retrieval values (OPEN-33).

### Baseline acceptance
`tests/eval/layer_b/baselines/baseline-v1.json` is accepted as the first verified baseline for M4, with the reference threshold 0.30. The file itself is immutable and is not edited. Its embedded fields describe its state when it was generated on 2026-11-27, and this record supersedes them:
- `baseline.status`: "candidate";
- `provenance.verification`: "step 1 (claude-code) only";
- `reference_threshold_status`: "provisional";
- `verdict.owner_review`: "pending".

Later runs are compared against it with `layer_b/compare.py` under the benchmark policy.

### Approval
Approved by the Owner on 2026-12-08: the threshold 0.30, with the safety-margin reason above, `top_k` 5, chunks 512/64, the chunk-size conclusion and the acceptance of `baseline-v1.json`. Recorded from the Owner's instruction in the M4 session that day to resolve the remaining baseline and ADR blockers, and from the Owner's choice of "0.30, safety margin" over "0.35, leaner context". Earlier, the Owner had approved 512/64, `top_k` 5 and 0.30 in principle, with no claim of optimality.

## Consequences
- 0.30 is the M4 value. The code default does not change, so no deployment or configuration change follows from this record.
- This record satisfies the ADR 0014 and verified-baseline parts of M4-EX7. The last part of M4-EX7, the deferred M6 work, is listed in `docs/milestones/M4/handoff.md` (section "Deferred to M6", 2026-12-08). The final handoff in M4-08 carries that list. The other M4 gates are separate.
- Production may run chat in `admin_only` for the deployed check. The Owner's move to `enabled` is a separate decision (plan section 15), no longer blocked by this record.
- The final optimization of these values is M6 (OPEN-03, M6-00): a larger set with separate development, validation and held-out test sets (M6-01), with `baseline-v1.json` kept as historical regression evidence.
