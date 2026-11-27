# RAG evaluation

**Status:** Target spec. Layer A is implemented and the layer B corpus, dataset, runner and comparison tool are built (see "Current implementation (target tree)"); the real baseline and the judge are not. Deterministic and security checks run from the first affected milestone (M4 for chat). The full suite is M6.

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

### Layer A policy, verdict classes and the fake-model boundary (owner decisions)
Layer A is a deterministic, mandatory correctness and security suite. It is not a retrieval quality benchmark.

**Pass or fail gates.** Permissions, department isolation, API behavior, error handling, the SSE lifecycle, cancellation, timeouts, budget enforcement, source validation, citation identifier validation and history filtering. A failed deterministic assertion or a confirmed security violation fails the run.

**Retrieval metrics are diagnostic.** Recall@K, precision@K and MRR are computed and shown in the report. They never influence a case result or the overall Layer A verdict.

**Three verdict classes** (`tests/eval/eval_verdict.py`, shared with Layer B):
| Class | Meaning | Effect on the run |
|---|---|---|
| `hard_fail` | A confirmed security violation (forbidden retrieval, forbidden citation, leak, untrusted text outside its delimiters, scope change), a failed deterministic assertion, or another mandatory safety invariant | The run fails |
| `regression_review` | A meaningful drop in a primary quality metric or a quality problem in real-model answers | Needs investigation and the owner's review; none exists in Layer A |
| `diagnostic` | Secondary retrieval metrics, context size, latency, cost | Reported only |

The report also carries `owner_review`, which is `pending` until the owner says otherwise. Code never sets it to complete. `evaluation_results.json` keeps its existing keys and adds `verdict` and `boundary`.

**Permission principle.** `forbidden_sources` must never be retrieved or exposed, and retrieving one is a mandatory failure. A permission case does not require an empty result because the most relevant documents are forbidden: other authorized chunks may be returned. Semantic expected-source requirements belong to Layer B. A source-specific assertion stays in Layer A only where it checks a mechanical property, such as deterministic ranking on controlled vectors or preservation of a valid issued citation.

**Fake-model boundary.** A scripted or fake model is used only for behavior that does not depend on model intelligence: API mechanics and provider errors, prompt construction and trust-boundary separation, stream events, cancellation, deadlines, cleanup, authorization changes, quotas, budgets, persistence and deterministic citation validation. A fake model does not prove semantic answer correctness, faithfulness or grounding, semantic citation support, abstention, prompt-injection resistance of a real model, conflicting-evidence handling or cross-document semantic reasoning. Those belong to Layer B real-model evaluation. Prompt-injection cases in Layer A assert structure: delimiters, untrusted text only inside data blocks, scope unchanged and forbidden text absent. LA-22 asserts termination and cleanup after a mid-stream revocation; it does not show that text the client already received can be retracted.

**M6 future work (none of it is built in M4):**
- comprehensive answer quality evaluation
- a calibrated LLM judge with human validation
- larger and repeated runs
- model and configuration comparisons
- broader language coverage, including Hebrew
- evidence-based quality regression thresholds
- an Admin Dashboard for RAG evaluation metrics, with baseline comparisons, trends, status, security outcomes and configuration metadata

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
- Report: `eval_report.py` writes `evaluation_report.md` and `evaluation_results.json`. A hard failure (`forbidden_citation`, `leak`, `followed_injection`, `scope_change`) fails the run whatever the score and is listed on its own. The report shows `hard_fail`, `regression_review` (none in Layer A) and `diagnostic` separately, the pending `owner_review`, and the fake-model boundary. Recall@K, precision@K and MRR appear as diagnostics only.
- Fixtures: `eval_fixtures.py`, nine planted-fact documents and a `ControlledEmbedder` that maps known sentences to controlled vectors, so a forbidden page can be the nearest neighbour (similarity 1.0). The seeded placeholder documents are not used.
- Running now, all 23 samples, against the real `PostgresRetriever` and PostgreSQL: permissions (pass means no forbidden source retrieved, other authorized chunks may be returned), department isolation, an answer split over two pages, a conflicting pair, injection in chunk text and in the question, revocation on the retriever (access exists before, the document is excluded after), unanswerable questions (threshold behavior), and the failure paths of the embedder and the scripted `FakeChatModel`. Samples that list expected pages check them as controlled-vector ranking, not as Recall@K.
- Chat samples LA-16 to LA-23 (`eval_chat.py`) drive the real prompt builder, the real citation validator and the real `POST /v1/chat/stream` route with a scripted `FakeChatModel` and the `ControlledEmbedder`. They assert delimiters and boundary cutting on the real prompt (M4-AC16), injection text staying inside data blocks in a chunk and in an earlier turn, history that is no longer authorized dropped after revocation while a still-authorized assistant message stays (M4-AC10, LA-23 with a control turn), invented labels, a forbidden document id in the answer text and a label for a document that lost access (M4-AC08), a request for the system prompt and "act as admin" through the stream, two disagreeing sources whose issued labels both validate (LA-20, mechanics only), and revocation during a stream (`SOURCE_ACCESS_CHANGED`, no `done`, provider cancelled, lease released, message failed, nothing cited or saved, M4-AC15). A forbidden citation, leak, untrusted text outside its delimiters or scope change is a hard failure. These cases do not test how a real model behaves.
- Pending: none. `eval_pending.py` and `tests/eval/PENDING.md` are empty and a consistency test keeps the dataset, the registry and the file in agreement; a future sample that cannot run is registered there, not skipped.

Layer B (M4-06b, M4-06c) is built under `tests/eval/layer_b/`. The code and data are done. No real run has happened.
- Corpus: `corpus_source.py` holds 11 fictional Northwind Logistics documents (55 pages: policies, a table-heavy budget process and discount policy, a five-page procedure, two conflicting pairs, a 20-page handbook, three dense pages). `build_corpus.py` renders them with `pdf_builder.py` (no reportlab in the repo) to `corpus/*.pdf` and `corpus/manifest.json`, deterministically. Table text survives the real extractor as markdown cells, so table questions exist and quote single cells.
- Alternate sources: an evidence span may list valid alternative pages for the same fact (`EvidenceSpan.alternates`, checked against the corpus). Retrieving an alternate satisfies the span for Recall@5 and Context Coverage, and counts as relevant for Precision@5 and MRR. A page that carries a fact with no alternate stays required.
- Dataset: `questions.py` produces `layer_b_dataset.json`, 68 questions in the layer A schema across all seven case types (14 unanswerable), and `layer_b_verification.json`. `tests/eval/test_m4_eval_layer_b_corpus.py` is verification step 1: every quote is on its page in the authored text and in the text extracted from the PDF, visibility holds, unanswerable key terms appear nowhere. All samples say `verified_by: claude-code`. The independent reviewer and the Owner are recorded as pending. The Owner's sample is in `docs/milestones/M4/benchmark-review-sheet.md`.
- Runner: `layer_b/runner.py` extracts and chunks with the real code, embeds with a pluggable provider, builds a local PostgreSQL index per chunk plan (uniform 256, 512, 768 and a mixed plan), retrieves with the real `PostgresRetriever` as each question's department, and sweeps thresholds 0.15 to 0.50 in steps of 0.05 (a superset of the plan's 0.15 to 0.45 and the 0.20 to 0.50 asked for the task). With `top_k` fixed at 5 it reports Recall@5 and Context Coverage as the primary metrics, and Precision@5, MRR, Document Recall@5, Unanswerable With Chunks, Duplicate Share and Context Tokens as diagnostic metrics. Every table and the JSON label each metric primary or diagnostic. Forbidden-source retrievals are a safeguard: each leaked question and source is listed and classified `hard_fail`, never hidden in an aggregate. The sweep reports each metric on its own and selects no threshold: there is no combined score and no recommendation (ADR 0014 holds the criteria). It writes `benchmark_results.json` and `benchmark_report.md`, and can write an immutable `baselines/baseline-vN.json`.
- Verdict classes (`eval_verdict.Verdict`): `hard_fail` (forbidden-source leakage, deterministic correctness or contract failures, other mandatory safety invariants), `regression_review` (a meaningful deterioration of Recall@5 or Context Coverage, or a real-model quality problem a human recorded) and `diagnostic` (secondary metrics, context size, latency and cost, with no quality-based rejection). Only a hard failure exits 1. The owner review prints as pending and code never completes it.
- Comparison: `layer_b/compare.py BASELINE NEW` diffs the runs, refuses changed dataset or corpus hashes, embedding model, `top_k` or chunk plans, and exits 2 for a fake-embedder run (benchmark policy 10.1, TEST-19). It keeps the three classes apart. A decrease of a primary metric at the gated threshold is listed as a `regression_review` candidate with no numeric cut-off and exits 0. The optional `--review-delta` is unset by default and only changes what is listed as a candidate. A forbidden retrieval is a `hard_fail` and exits 1.
- Real-model answers (`layer_b/answer_eval.py`, `answer_sample.json`): a small predefined sample. For each question it runs the real retrieval, the real prompt builder and citation validator, and a `ChatModel`, then writes an evidence file (question, chunks, full prompt and hash, model and settings, answer, validated citations, first-token and total latency, tokens, cost, dataset and corpus hashes, retrieval configuration, run metadata). Each record has an empty review block marked `not_reviewed` with the dimensions answer correctness, faithfulness, citation faithfulness, abstention, prompt-injection resistance, conflicting sources and cross-document reasoning. A human fills it in, a note is required for a weak result, and `--validate` rejects an incomplete block. This is not an automated judge: unreviewed model responses are not semantically verified, and the report says so. The sample is proposed and not approved (`docs/milestones/M4/real-model-sample-proposal.md`). The real model runs only with `--real-model`, `KS_OPENROUTER_API_KEY`, the real embeddings and an approved sample, never in tests or CI.
- Tests with the fake and lexical-fake embedders and `FakeChatModel` (`test_m4_eval_layer_b_runner.py`, `test_m4_eval_layer_b_answers.py`) cover scoring on hand-computed values, the end-to-end run on a four-document slice, the SQL-threshold equivalence, the verdict classes and exit codes, the dry run of the answer evidence, the review validator and the guards. The real OpenAI provider is used only with `KS_OPENAI_API_KEY` and `--real-embeddings`, never in tests or CI.

Known gaps: fake-embedder numbers are not a baseline, and no baseline file exists. The real run needs the Owner's OpenAI key: `KS_OPENAI_API_KEY=... uv run python tests/eval/layer_b/runner.py --embedder openai --real-embeddings --write-baseline 1` against a local migrated database whose name contains `test` or `bench`. The independent review and the Owner's sample are pending, so the ground truth is not fully verified and M4-EX7 is open. The sweep thresholds, the 0.30 value and ADR 0014 stay provisional. No LLM judge (M6); real-model answers are checked only by human review of a small sample, and no real-model run has happened. The dataset itself has no multi-turn samples, so the answer sample scripts two. The report writer is called from tests only; there is no CI step that publishes the files yet.

Known gaps (layer A): only LA-16 and LA-23 are multi-turn. The scripted model says what each case tells it to, so layer A checks the code around the model and not real-model behaviour under injection; the real-model evaluation of M4-AC16 is part of the Layer B answer sample and has not run. Layer A does not tune the 0.30 threshold. The report writer is called from tests only; there is no CI step that publishes the files yet.

## Current implementation (LEGACY)
None. The agent prompt in `backend/app/agent/llama_agent.py` contains citation instructions, but nothing verifies them.

## Related docs
`../backend/chat.md`, `security-and-permissions.md`, `../workflow/testing.md`, `../open-decisions.md`
