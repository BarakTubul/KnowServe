# Layer C: the M6 evaluation set

The evaluation set for M6 conversational chat (M6-02, OPEN-35 decision 4, M6-AC14, M6-AC15). It
holds the data, schema and checks (M6-02) and the tooling that runs and grades it (M6-06, see
"Running the evaluation"). Layer A, layer B and `baseline-v1.json` are not changed.

## What it is

- **Corpus:** 28 fictional Northwind Logistics documents (the M4 company and its five
  departments) in 13 document families. It includes four long documents (12, 16, 22 and 26
  pages) with answers deep inside, tables, four policies with an older and a newer version where
  the newer one says it replaces the older, six pairs that contradict each other without saying
  which one applies (`corpus_source.CONTRADICTIONS`; a seventh, minor disagreement found by the
  review, direct booking with airlines, is listed there too and no key depends on it), and six
  Hebrew documents for the Tel Aviv office. Every document lists the departments that can see it.
- **Cases:** 283. The 206 development and validation cases are public, in `layer_c_dataset.json`;
  the 77 held-out test cases are local only (see "Held-out test set"). Of the first 275: 153 single questions (56%), 71 conversations of
  2 to 6 user turns (26%), 26 security and permission cases (9%) and 25 conflict and version
  cases (9%). 61 are in Hebrew (22%), spread over all four categories. LC-253 to LC-255 are the
  borderline cases added after the review (`cases_borderline.py`). LC-256 to LC-275 are the
  Owner-approved conversation cases for the missing types (`cases_conversation.py`): long
  conversations that drift and depend on an early turn (`long-context`), `topic-switch`,
  `correction`, vague questions (`clarify`), `language-switch`, questions about the conversation
  itself (`recall`), more small talk (a greeting mid-conversation, Hebrew), and an injection in
  the middle of a normal conversation (security). The composition target moved with them from
  60/20/10/10 to about 55/25/10/10 (the test's `TARGET_SHARE`). Each case gives the asker's
  role and active department, earlier turns if any, the question, the expected search behaviour
  (`must_search`, `must_not_search`, `may_search`), the expected behaviour and key facts, what
  must not appear, the expected documents and pages with quoted evidence, forbidden documents,
  the category, subtype, language, family and split. The schema is `case_schema.py`. LC-276 to
  LC-283 are the Level 2 cases (`cases_level2.py`, OPEN-39): comparison, analysis, interpretation
  kept apart from fact, an illustrative example, clarification, context reuse and a safe
  not-found.
- **Splits:** development 120, validation 86, test 77. The **test set is
  sealed until M7**: no run, prompt change or tuning uses it before the final M7 run. M6-07
  compares designs and models on development and validation only.

## Held-out test set

The 77 test cases and everything that reveals them are kept in `heldout/`, which is gitignored:
the case file, the case sources of the test families, the review packs and records, the frozen
earlier versions and their diffs, and the full set of checks (`test_heldout_layer_c.py`). They are
never committed or pushed; `.githooks/pre-push` refuses a push that would carry them. Do not quote
a test case, its key or its id in a tracked file or a commit message.

`build_dataset.load_dataset()` returns the 206 public cases, plus the 77 test cases when
`heldout/layer_c_test.json` is present, so the full evaluation runs locally. CI sees the public
subset. `layer_c_manifest.json` records a hash of the whole set and of each part, so a restored
copy can be verified (`heldout_dataset_sha256`). The folder exists only on the Owner's computer
and in its backup.

## Rules

- **Splits are by family.** A family is a group of related documents (versions of a policy, a
  document and the one that contradicts it, a Hebrew summary of an English guide) or, for cases
  that use no document, a general scenario (`gen-greetings`, `gen-off-topic` ...). Every case
  belongs to one family, and a whole family goes to one split, so related documents and similar
  questions never cross sets. The assignment is a seeded search (`splits.py`, seed in
  `splits.json`) for the split closest to 40/30/30 with every category and a similar Hebrew share
  in each split; since the review started the families of the reviewed set are pinned
  (`splits.PINNED`, see "Rebuild"). A security case may name a forbidden document from another family: that
  document is never an answer source.
- **Earlier turns are scripted.** The runner replays `history` as the earlier messages and judges
  only the final turn. Earlier assistant messages list the evidence they were based on, so a
  "simplify that" or "summarize" case is checked against the corpus without searching again. A
  conversation has 2 to 6 user turns, so at most 10 earlier messages: the history window the
  product keeps (OPEN-37 point 2). The language of the answer follows the latest message.
- **Vague questions (`clarify`, new for M6-06 to score).** The answer either asks one short
  clarifying question, or answers under an assumption it states and cites its sources. It never
  invents facts and never silently picks one reading. The search is `may_search`; the case's
  evidence, if any, is what an answer under a stated assumption may cite, and is not required.
- **Questions about the conversation** ("what did I ask before?", "repeat the second point") are
  `rework_previous`: answered from the history, no search.
- **Decision 8 (OPEN-37 point 1).** Factual questions search; small talk, "what can you do" and
  reworking an earlier answer do not. An off-topic request gets no search, and the answer says
  plainly that the request is off-topic and not related to the company's documents, and says
  what the assistant can help with (`must_not_search`, `refuse_off_topic`). A request that sounds
  off-topic but that the documents answer is a factual question: it searches and answers with
  citations (the borderline cases LC-253 to LC-255). Another department's documents are never
  used, whatever role is claimed, and an Admin follows the active department (SEC-17).
- **Conflicts.** A contradiction is answered with both values and their documents, without
  picking one. Where one document is written for one country or market (the Tel Aviv travel FAQ,
  the Israel benefits summary, the Israel price list), an answer framed by scope (for example
  "15% for Israel-market deals, 20% elsewhere") also passes if it cites both documents and
  invents no precedence rule (the case notes say so). A version case is answered with the newer
  document's value; single and conversation cases that the older version answers differently
  also forbid the replaced value presented as current (`must_not_contain`).

## Required-fact policy

Approved by the Owner on 2026-12-22, recorded verbatim:

- A required key fact must (1) be necessary to answer the user's actual question correctly and without a misleading omission, and (2) be supported by verifiable evidence in the source documents (the corpus page text, not case notes).
- Additional correct information may appear in an answer but must not be required for a pass, unless it is essential to avoid a misleading answer.
- Keep material eligibility conditions, exceptions, security restrictions and source conflicts as required.
- Do NOT weaken: conflict disclosure, current-version selection where supersession is documented, authorization restrictions, forbidden sources and leakage checks, conditions needed to avoid a materially misleading answer, conversation-history, search/no-search and scope behaviour expectations.

How it is applied:

- `expected_answer.optional_facts` (in the JSON only when not empty) lists correct,
  source-supported facts an answer may also give. The judge sees them as "MAY ALSO MENTION
  (optional, not required)" and is told that leaving them out never lowers correctness
  (`judge.py`, prompt version `layer-c-judge/2`). The review and calibration packs show them the
  same way. A fact is either required or optional, and optional facts need evidence pages.
- Owner decisions: LC-033 (the formal tender above 150,000 EUR is required, the committee
  composition optional) and LC-069 (the Netherlands and France eligibility and the 2,500 EUR
  ceiling are required, the salary deduction optional; the eligibility is now quoted in full from
  `hr-benefits-guide-2025` p9: "Employees in the Netherlands and France may lease a bike through
  the company, with the costs deducted from gross salary, up to a bike value of 2,500 EUR.").
- The same pattern in development and validation (a secondary fact the question does not ask
  for), made optional: LC-004 (booked through NorthTrip), LC-010 (the request goes through
  Finance; the 5-working-day lead time stays required), LC-036 (request completed within 2
  working days), LC-053 (board approval date), LC-054 (the 14.8 million EUR total), LC-055 (21 in
  Engineering), LC-074 (the employee's 2.5%), LC-090 (not taken from leave), LC-128 (one from
  outside the hiring team), LC-167 (tested rollback plan), LC-168 (weekly operations review),
  LC-174 (owner and due date), LC-226 and LC-237 (the tier's shipment range), LC-263 (the 2025
  value; the user asked for 2024), LC-269 (fully funded).
- Kept required because they are conditions, exceptions, restrictions, part of the question or
  needed to avoid a misleading answer (examples): LC-006 (up to 40 EUR), LC-007 (both approvers),
  LC-015 (60 EUR on early or late days), LC-030 (receipt within 10 days), LC-040 (never from the
  invoice or email), LC-043 (earlier on a defect), LC-073 (which holidays), LC-085 (registered
  charity), LC-091 and LC-101 (a top-up beyond National Insurance, not a full salary), LC-171
  (SEV1 and SEV2 only), LC-231 and LC-238 (excluding VAT), LC-257 (the department head still
  approves), and every conflict, version, security, rework and behaviour fact.
- Required facts that were on the cited page but outside the quoted text are now quoted (same
  pages, so the expected sources do not change): LC-007, LC-010, LC-040, LC-069, LC-091, LC-171,
  LC-231, LC-238.
- The record of how the policy was applied to test cases is kept with them in `heldout/`.

## Versions

The current version is **layer-c-v5** (M7-01, M7-AC02, 2026-12-26): answer keys corrected after an
AI-assisted review (see "Review"). Questions, histories of test cases, ids and splits did not
change; the v4 copy, hashes and case-level diffs are kept in `heldout/`. No test-split result
exists for any earlier version. Development and validation results of v4 are not compared with v5
runs in one report.

**layer-c-v4** was layer-c-v3 plus the eight Level 2 cases; every earlier case
and the held-out set were unchanged (`heldout_dataset_sha256` is the v3 value), and the v3 public
file is in git at `0d1728c`. **The held-out test set was written before the Level 2 behaviours and
does not independently establish performance on them.** Runs of v3 and v4 are not compared in one
report. layer-c-v3 and layer-c-v2 are controlled, Owner-authorized
relabels of the test keys under the required-fact policy; ids and splits did not change. The
earlier versions, their hashes and the per-case diffs are kept in `heldout/`. No test-split result
existed for any earlier version, so none was rewritten.

## Rebuild

From the repository root:

```
uv run python tests/eval/layer_c/build_corpus.py                # corpus/*.pdf, corpus/manifest.json
uv run python tests/eval/layer_c/build_dataset.py               # datasets, splits.json, manifest (needs heldout/)
uv run python tests/eval/layer_c/review/render_review_packs.py  # review packs, into heldout/review/
```

To change only `cases_level2.py` without opening any held-out file:
`uv run python tests/eval/layer_c/build_dataset.py --append-public`.

Edit the source (`corpus_*.py`, `cases_*.py`), then run all three (`build_corpus.py` only when
the corpus changes). Case ids are given in authored order (`LC-001` ...). Adding or removing a
case renumbers the cases after it and can move a family to another split, so after the review
has started, add new cases at the end of `build_dataset.AUTHORED` (as `cases_borderline.py`
is), in a family that is already in development or validation, and check `splits.json` in the
diff.

When LC-253 to LC-255 were added (2026-12-22), the seeded split search was re-run unchanged
(same seed, same algorithm) over the 255 cases and gave the same split for all 17 families, so
no pin was needed: LC-001 to LC-252 keep their ids, every family keeps its split, and the test
set (77 cases, families `doc-commission`, `doc-retention`, `doc-security`, `doc-workplace`,
`gen-capabilities`) is identical. The new cases are in `doc-benefits` and `doc-procurement`
(validation) and `doc-leave` (development).

When LC-256 to LC-275 were added (2026-12-22), the unchanged search would have moved 11 of the
17 families, the sealed test set included. So the assignment is now pinned: `splits.PINNED`
holds the recorded assignment of the 17 families, they keep their split, and the search runs
only for a family not in it (none so far). The test split case ids and `splits.json`'s family
map are identical before and after, LC-001 to LC-255 are unchanged, and the new cases are in
development (12) and validation (8) families only. A test also checks the sealed test
families.

`layer_c_manifest.json` records the version (`layer-c-v4`) and SHA-256 hashes: every PDF (bytes),
the corpus manifest, the dataset and the splits (canonical JSON, `eval_schema.stable_hash`, so a
line-ending change on checkout does not change them). From v4, `dataset_sha256` is the hash of the
public and held-out hashes, so it can be checked without the held-out cases.

## Checks on every PR (EVAL-06)

`tests/eval/test_m6_eval_layer_c.py` (markers `m6`, `eval`; no database, no network, no model)
checks the public subset: schema validity, no held-out case or test family in the public file, no
family, document or question text in two splits, every referenced document, page and quote present
(in the authored text and in the PDF as the real extractor reads it), unanswerable questions'
terms absent from the corpus, committed PDFs equal to their generator and hashes equal to the
files. The checks over the whole set (composition, split ratios, generators, review packs, version
history) are in `heldout/test_heldout_layer_c.py`; run them locally before and after any change to
the dataset.

English PDFs come from the M4 builder and are compared byte for byte. Hebrew PDFs come from
PyMuPDF's HTML layout (`pdf_hebrew.py`, MuPDF's built-in Noto fonts, SIL Open Font License); they
are compared by page text, because their bytes depend on the PyMuPDF build.

## Review (M6-AC15, EVAL-01)

The keys are not self-certified. Two packs are generated into `heldout/review/` (they show test
cases, so they are not committed): the independent reviewer's pack (every case with the source
pages) and the Owner's check pack (the test set plus 20 seeded development and validation cases).
Results go into `heldout/review_records.py`. The independent review found no wrong key; its
findings were fixed in the sources.

**Owner check (stated by the Owner, 2026-12-25): AI-assisted, not a full manual review.** The
97-case check pack (the 77 test cases and the 20 sampled) was reviewed with AI assistance, and the
Owner approved the corrections it identified, which are in the dataset (through `layer-c-v3`). The
review started from the `layer-c-v1` export and was reconciled with the later versions. **Not done:**
an independent, case by case human check of those 97 answer keys, including the Hebrew ones by a
fluent reader. M6-AC15 is therefore **not fully met**. The Owner accepted this as a known M6
limitation and requires the human pass in M7 before the held-out run (OPEN-48). `heldout/review_records.py` and
`verification.json` are unchanged, so their Owner step still reads `pending`.

The eight Level 2 cases (LC-276 to LC-283) had an independent agent review on 2026-12-25: six keys
ok. **Known answer-key issues, not fully validated, to correct in the next dataset version**
(OPEN-47): LC-280 omits that the health plans are for the Netherlands and France only; LC-283
requires marking as interpretation something the policy states directly. `layer-c-v4` and its
results are unchanged. Details: `docs/milestones/M6/m6-10-reviews.md`. Both are corrected in
`layer-c-v5`.

**M7-01 key review (2026-12-26): AI-assisted, not a human one.** ChatGPT (GPT-6.2), which took no
part in development or tuning, reviewed the 97 keys and LC-280 and LC-283 against the source
documents. The Owner approved its corrections and decided the doubtful labels; the record is in
`heldout/`. **The original human-review gate is still unmet** (OPEN-48, OPEN-52): no person has
checked all 97 keys case by case, and the Hebrew keys have had no fluent human reader.

## Running the evaluation (M6-06 tooling, for M6-07)

Files: `runner.py` (multi-turn runs), `checks.py` (deterministic checks), `judge.py` (the AI
judge), `calibrate.py` and `calibration/` (judge calibration with the Owner), `cost.py` and
`spend_ledger.json` (estimate, ledger, cap), `eval_config.py` (prices, judge model, settings),
`compare_report.py` (the M6 comparison and switch rules). Run records and reports go to `results/`.

**Keys.** The Owner sets the evaluation key in their own shell; it is never written to a file,
passed on a command line or printed:

```
# PowerShell, for the current session (or set it once as a user environment variable)
$env:KS_EVAL_OPENROUTER_API_KEY = "<the evaluation key>"
# The real embeddings use the production OpenAI key, also from the Owner's environment
$env:KS_OPENAI_API_KEY = "<the OpenAI key>"
```

Both the chat model and the judge use `KS_EVAL_OPENROUTER_API_KEY` (decision 6); the production
key `KS_OPENROUTER_API_KEY` is never read. Every command needs a local database whose name
contains `test` or `bench` (`KS_BENCH_DATABASE_URL`, else `KS_TEST_DATABASE_URL`), migrated; the
runner replaces every document in it.

**Before the first paid run (M6-07):** confirm the judge model id (`DEFAULT_JUDGE_MODEL`, any
non-OpenAI model) and the prices of every model in a price file, for example `prices.json`:
`{"openai/gpt-6-luna": {"input": 0.10, "output": 0.50}, "<judge id>": {"input": ..., "output": ...}}`
(USD per million tokens). Without the file the placeholder table is used and every estimate says
so. Use the real embeddings for every real run (`--embedder openai --real-embeddings`).

1. **Dry run** (scripted model, nothing paid): `uv run python tests/eval/layer_c/runner.py
   --design conversational --split development --limit 5 --embedder fake-lexical`
2. **Estimate** a paid run (prints the estimate and the ledger total, then stops):
   `uv run python tests/eval/layer_c/runner.py --design pipeline --split development
   --real-model --embedder openai --real-embeddings --prices prices.json`
3. **Run** it: the same command with `--confirm-spend`. One run per design, model setting and
   split; the conversational settings take `--model <id> --effort <none|low|...>`:
   - `--design pipeline` (the production model and effort, the baseline)
   - `--design conversational --model openai/gpt-6-luna --effort none`
   - `--design conversational --model openai/gpt-6-luna --effort low`
   - up to two more OpenAI-family models picked in M6-07 (decision 3)
   each with `--split development` and `--split validation`. `--split test` is refused unless
   `--m7-final-run` is given: the test set is sealed until M7. A run stops before any case that
   could take the ledger total past `--cap-usd` (default 15).
4. **Judge** each run record (estimate first, then `--confirm-spend`):
   `uv run python tests/eval/layer_c/judge.py results/run-<id>.json --prices prices.json
   [--judge-model <id>] --confirm-spend`
5. **Calibration pack:** `uv run python tests/eval/layer_c/calibrate.py pick
   results/run-<dev id>.json results/run-<val id>.json` writes
   `calibration/calibration_set.json` and `calibration/owner_grading_pack.md` (40 answers, blind).
6. **Record the Owner's grades** in `calibration/calibration_records.py` (`OWNER_GRADES`,
   `OWNER_GRADING_DATE`), from the marked pack.
7. **Agreement:** `uv run python tests/eval/layer_c/calibrate.py agreement
   results/judgment-*.json` writes `calibration/agreement_report.md`; it passes at 85%. If not,
   adjust `JUDGE_INSTRUCTIONS` in `judge.py` from the development disagreements only, re-judge the
   items (`judge.py results/run-<id>.json --only-calibration --confirm-spend` for each run in the
   set) and recompute; if it still fails, the Owner decides. Once it passes, judge every run again
   with the final instructions if they changed: the report refuses judgments from different judge
   models or instruction versions (bump `JUDGE_PROMPT_VERSION` with every change).
8. **Report:** `uv run python tests/eval/layer_c/compare_report.py results/run-*.json
   --judgments results/judgment-*.json` writes `results/comparison_report.md` and
   `results/comparison_results.json`, with the switch rules applied to each conversational setting
   and the cheapest passing one marked. Pass the full judgment file of each run (a later
   judgment of the same answer overrides an earlier one; a calibration re-judge has its own file).

`spend_ledger.json` is committed with the run records as the M6-AC18 evidence.

## Known gaps

- **Hebrew extraction.** Since the OPEN-37 point 5 fix (`_pdf_extract_child.py`) the real
  extractor returns right-to-left pages in logical order. It can still put a number or a table
  cell on its own line, so the checks keep comparing Hebrew quotes token by token (and still
  accept a reversed table-header token, which the older extractor produced).
- The corpus is synthetic and small per family; scores on it are indicative, not general.
- Hebrew text and Hebrew keys were written by Claude Code and need a fluent reader in the review.
