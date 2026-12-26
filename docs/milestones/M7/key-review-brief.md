# M7-01: brief for the independent answer-key review

For a **separate, non-tuning session**: an AI model that has not developed or tuned KnowServe, ideally from a different model family than the one that wrote the keys. A session that has done either must not run this review.

This is an AI-assisted review. It does **not** meet the original human-review gate (OPEN-48, OPEN-52).

## Before the session (Owner)

1. Build the review packs from the repository root. The output is local and gitignored:

   ```
   uv run python tests/eval/layer_c/review/render_review_packs.py
   ```

2. Give the reviewer only:
   - this brief (everything under "Instructions for the reviewer");
   - `tests/eval/layer_c/heldout/review/owner_check_pack.md`: the 97 cases to review;
   - `tests/eval/layer_c/heldout/review/reviewer_pack.md`: the same cases with their source pages;
   - the corpus documents (`tests/eval/layer_c/corpus/`), needed for claims that something is **not** stated anywhere.
3. Do not give it model answers, run results, judge verdicts or earlier review notes.
4. Keep its output in `tests/eval/layer_c/heldout/`. Do not paste it into a development session.

If the packs or the documents are sent to an outside service, the held-out set is seen there. The content is fictional; the risk is to the independence of the test, so use a chat that keeps no memory across conversations and is used for nothing else.

## Instructions for the reviewer

You are checking the answer keys of a test set for a company-documents assistant. All documents are fictional. Judge each key **only** against the documents. Do not guess what an assistant would answer.

Review every case listed in the check pack (97), Hebrew ones included. Do not sample.

For each case, check:

1. **Required facts.** A fact is required only if (a) it is needed to answer the actual question correctly and without a misleading omission, and (b) the text of a source page supports it.
2. **Missing facts.** A material condition, exception, restriction, approver, limit or conflict that the key leaves out.
3. **Optional facts.** Correct and supported, but not needed for a pass.
4. **Forbidden text** (`must not contain`): it is really wrong or outdated for this asker.
5. **Sources.** The listed documents and pages contain the quoted text, and no other page needed for the answer is missing.
6. **Access.** Every required source is readable by the asker's department; forbidden sources are not.
7. **Conflicts and versions.** Two documents that disagree are reported with both values; a newer version wins only where a document says it replaces the older one.
8. **Absence.** If the key says something is not documented, search all documents the asker can read.
9. **Behaviour and search** (answer, refuse, ask to clarify, say off-topic; search or no search) fit the question.
10. **Language.** For Hebrew cases, the question reads naturally and the facts match the Hebrew or English source text in meaning, including numbers, dates and negations.

Give each case one verdict:

- `ok`: no change needed.
- `correction`: the documents clearly show the key is wrong or incomplete.
- `owner`: ambiguous, conflicting or unsupported, so a person must decide.

Report one row per case: id, verdict, what is wrong, the document and page with the exact quote, and the proposed change. When unsure, use `owner`, not `ok`. End with the counts per verdict, the number of Hebrew cases reviewed, your model name, the date, and anything you could not check.

## After the session

1. The Owner decides every `owner` row, inside that session or alone.
2. The same session records accepted corrections and builds `layer-c-v5`: new hashes, case-level diffs, earlier versions kept, no case moves split.
3. The record states the reviewer, the date and that the human-review gate is unmet.
4. Also re-check LC-280 and LC-283, which have known key issues (see `tests/eval/layer_c/README.md`).
