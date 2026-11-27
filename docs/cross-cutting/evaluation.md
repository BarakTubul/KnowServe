# RAG evaluation

**Status:** Target spec. Layer A is implemented (see "Current implementation (target tree)"); layer B, the baseline and the judge are not. Deterministic and security checks run from the first affected milestone (M4 for chat). The full suite is M6.

## Purpose
Measure retrieval and answer quality, and catch security regressions, reproducibly. The design of the fictional corpus is deferred (DEF-01) and not decided here.

## Target requirements
| ID | Requirement | Milestone |
|---|---|---|
| EVAL-01 | A hybrid golden dataset combines human-written and LLM-synthetic samples, and **every sample is human-verified**. Each sample has expected sources, pages, department and revision. Cases include negatives, partial, conflicting, multi-turn and prompt-injection. | M4 (seed) / M6 |
| EVAL-02 | Retrieval metrics are computed at document and chunk level: Recall@K, Precision@K and MRR. References stay stable across re-chunking (for example by document, revision and page). | M4/M6 |
| EVAL-03 | Answer and citation quality is judged by deterministic checks, an LLM judge and human calibration. | M6 |
| EVAL-04 | Deterministic citation checks (existence and authorization, CHAT-11) are kept separate from semantic grounding. A citation that exists does not prove the claim is supported. | M4 |
| EVAL-05 | Security failures (leaks, followed injections, forbidden citations) are **hard failures**, reported individually and never hidden inside an aggregate score. | M4 |
| EVAL-06 | Gates are progressive: deterministic and security checks run on every PR; small real-model checks run only for relevant changes; the full real-model suite runs manually or periodically. | M4/M6 |
| EVAL-07 | AI quality thresholds are informational until a baseline exists, and later gate regressions. Threshold values are OPEN-08. | M6 |
| EVAL-08 | The approved baseline is immutable and changes only after human review. Each run records the versions of the dataset, model, config and document revisions. | M6 |
| EVAL-09 | Only suspicious or borderline cases are re-run. Reports distinguish judge stochasticity from model variability. | M6 |
| EVAL-10 | Each run outputs `evaluation_report.md` and `evaluation_results.json`, with per-case details, evidence, deltas, failures, coverage/gaps and provenance. | M4/M6 |

### Layers and the regression policy (added by the M4 plan, OPEN-32)
| ID | Requirement | Milestone |
|---|---|---|
| EVAL-11 | Evaluation has two layers. Layer A is deterministic: small controlled fixtures, fake embeddings and a scripted fake LLM, covering permissions, department isolation, citation validation, revocation, prompt-injection containment and failure paths, run on every PR. Layer B is a representative benchmark: realistic fictional organizational documents with substantive content, verified question-to-source and page ground truth (about 8 to 10 documents and 60 to 80 questions for the M4 baseline), answerable and unanswerable questions, real embeddings, with retrieval measured independently of chat generation. For the M4 baseline, Claude Code checks every question against a quoted evidence span in the source, an independent reviewer checks difficult and ambiguous cases where practical, and the Owner reviews a representative sample (conflicting, unanswerable, cross-document, ambiguous or multi-page). A material error in the sample expands verification before the baseline is accepted. This differs from EVAL-01's rule that every sample is human-verified, applies to the M4 baseline only, and M6 restores full human verification or asks the Owner to approve the same process. The placeholder seed documents are not used to tune retrieval. A versioned baseline (dataset hash, corpus hash, embedding model, chunk settings, `top_k`, threshold, results) is stored, and a comparison tool reports deltas against it. A material change that may affect RAG quality is compared with the baseline before approval (`../workflow/testing.md`, TEST-19). The limits of the set are written in each report. DEF-01's wider corpus design stays deferred. | M4 (first baseline) / M6 |

## Required tests
| Req | Level | Scenario | Expected |
|---|---|---|---|
| EVAL-01 | review | Dataset schema validation | every sample has `verified_by`, expected sources/pages/department/revision and a case type |
| EVAL-02 | unit | Metric functions on hand-computed fixtures | exact Recall@K / Precision@K / MRR |
| EVAL-03 | review | Judge prompt and calibration set | a human-calibrated agreement sample is recorded in the report |
| EVAL-04/05 | unit | Report with one leaked citation and a high aggregate score | run marked failed; the leak listed individually |
| EVAL-06 | CI | PR touching only frontend CSS | no real-model eval triggered; deterministic checks run |
| EVAL-07 | unit | Score below a threshold before / after a baseline exists | informational warning / failing gate |
| EVAL-08 | unit | Run against a changed dataset hash without an approved baseline | comparison refused / flagged |
| EVAL-09 | unit | Borderline case re-run | the re-run is recorded separately with the judge and model seeds/variance noted |
| EVAL-10 | unit | Report generation | both files produced with the required sections and fields |

## Current implementation (target tree)
Layer A (M4-06a) is built under `tests/eval/` and runs with `uv run pytest tests/eval` (markers `m4`, `eval`; the database tests also carry `integration` and need the local database).
- Dataset schema: `eval_schema.py` (pydantic, `extra="forbid"`, no defaults on the EVAL-01 fields). `layer_a_dataset.json` holds 23 samples, all `verified_by: claude-code`. `check_against_corpus` checks every quote against its page, every page and revision, and the visibility of expected and forbidden documents.
- Metrics: `eval_metrics.py` (recall@k, precision@k over the returned results, MRR, the share of unanswerable questions that still return chunks, citation validity, leaked citations), tested on hand-computed fixtures.
- Report: `eval_report.py` writes `evaluation_report.md` and `evaluation_results.json`. A hard failure (`forbidden_citation`, `leak`, `followed_injection`, `scope_change`) fails the run whatever the score and is listed on its own.
- Fixtures: `eval_fixtures.py`, nine planted-fact documents and a `ControlledEmbedder` that maps known sentences to controlled vectors, so a forbidden page can be the nearest neighbour (similarity 1.0). The seeded placeholder documents are not used.
- Running now, all 23 samples, against the real `PostgresRetriever` and PostgreSQL: permissions, department isolation, an answer split over two pages, a conflicting pair, injection in chunk text and in the question, revocation on the retriever, unanswerable questions, and the failure paths of the embedder and the scripted `FakeChatModel`.
- Chat samples LA-16 to LA-23 (`eval_chat.py`) drive the real prompt builder, the real citation validator and the real `POST /v1/chat/stream` route with a scripted `FakeChatModel` and the `ControlledEmbedder`. They assert delimiters and boundary cutting on the real prompt (M4-AC16), injection inside a chunk and inside an earlier turn, history dropped after revocation (M4-AC10), invented labels, a forbidden document id in the answer text and a label for a document that lost access (M4-AC08), a request for the system prompt and "act as admin" through the stream, conflicting sources cited both (LA-20), and revocation during a stream (`SOURCE_ACCESS_CHANGED`, nothing cited or saved, M4-AC15). A forbidden citation, leak, followed injection or scope change is a hard failure.
- Pending: none. `eval_pending.py` and `tests/eval/PENDING.md` are empty and a consistency test keeps the dataset, the registry and the file in agreement; a future sample that cannot run is registered there, not skipped.

Known gaps: no layer B (M4-06b, M4-06c), no baseline and no comparison tool, no LLM judge (M6). Only LA-16 and LA-23 are multi-turn. The scripted model says what each case tells it to, so layer A checks the code around the model and not real-model behaviour under injection (the opt-in real run of M4-AC16 is not done). The similarity threshold of 0.30 is provisional and layer A does not tune it. The report writer is called from tests only; there is no CI step that publishes the files yet.

## Current implementation (LEGACY)
None. The agent prompt in `backend/app/agent/llama_agent.py` contains citation instructions, but nothing verifies them.

## Related docs
`../backend/chat.md`, `security-and-permissions.md`, `../workflow/testing.md`, `../open-decisions.md`
