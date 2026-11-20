# ADR 0014: M4 retrieval parameters and the threshold benchmark

Status: **draft, open exit gate (M4-EX7).** The values below are provisional. M4 cannot be marked complete until this record holds the evidence-based threshold and the Owner has approved it. If the benchmark or the Owner's sample review is delayed, implementation continues and M4 stays incomplete. Nothing waives this record, and an unverified threshold is never treated as final.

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
- The runner sweeps the threshold from 0.15 to 0.45 and reports recall, precision, MRR and the share of unanswerable questions that still return chunks, at each step.
- A mixed chunk-size comparison (256, 512, 768 and one mixed index) reports retrieval quality, duplicate retrieval, context coverage and context tokens per answer (M4-AC32).
- The first versioned baseline stores the dataset hash, corpus hash, embedding model, chunk settings, `top_k`, threshold and results. The comparison tool reports deltas against it (benchmark policy in `docs/cross-cutting/evaluation.md`).

## Result
Not yet available. To fill in, after the benchmark runs: the selected threshold, the sweep table, the reasons, the baseline file name, the Owner's sample review and the Owner's approval with its date.

## Consequences
Until this record is accepted, production may run chat in `admin_only` for the deployed check, but the Owner's move to `enabled` waits for it (plan section 15). The final optimization of these values is M6.
