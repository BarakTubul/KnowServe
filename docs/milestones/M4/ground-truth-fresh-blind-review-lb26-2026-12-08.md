# Fresh blind ground-truth check of LB-26 (step 2, 2026-12-08): raw reviewer output

This is the unedited answer key written by the independent reviewer (a separate agent with no authoring context) on 2026-12-08. It is kept in the repository so the check stays auditable. The reviewer saw the question as Q-D (LB-26). It was given only the 11 PDFs, the department access table and the question. It was told not to open the dataset, the manifest, any other file under `tests/`, `docs/`, any `.md` file or the git history. Claude Code compared this key to the labels afterwards. The comparison is in `ground-truth-owner-review.md` section 3.

The reviewer's own headings, quotes and wording are unchanged below. The text dump and script it mentions were temporary files, not kept in the repository. They can be regenerated from the PDFs with pymupdf.

---

## Method
I extracted text page by page (1-based) with pymupdf (`page.get_text()`). The script ran from the m4-eval-policy worktree via `uv run --no-sync python`. I extracted only the 7 PDFs that finance can read: hr-leave-policy, hr-handbook, fin-travel-2024, fin-travel-2025, fin-budget-process, legal-contract-approval and sales-discount-policy. I read the full dump. The script and dump are `C:\Users\97252\AppData\Local\Temp\claude\d1a19f119880baea\e158ff74-4eac-4056-a2c4-2a4a66602d14\scratchpad\lb26-blind\extract.py` and `C:\Users\97252\AppData\Local\Temp\claude\d1a19f119880baea\e158ff74-4eac-4056-a2c4-2a4a66602d14\scratchpad\lb26-blind\fin.txt`.

I did not open the 4 PDFs that finance cannot read (hr-onboarding, eng-oncall-runbook, eng-incident-response, legal-nda-template). I did not open manifest.json, anything else under tests/ apart from the PDFs, anything under docs/, any git history or any .md file. I saw no labels and edited nothing in the repo. Quotes below follow the extracted text, including its line breaks, which are joined with spaces.

## Q-D [finance]: "When are draft budgets due, and when must a budget variance be explained?"

### 1. Answer
- **Draft budgets:** departments (department heads) submit their draft budgets by **15 October**. Budget planning starts in September, and the fiscal year is the calendar year.
- **Variance explanation:** a variance must be explained when it is **above 8 percent of the quarterly budget**, and the explanation is due **within 10 business days**.

### 2. Evidence
- **Draft budgets, fin-budget-process p1:** "Departments submit their draft budgets by 15 October and the CFO approves the consolidated budget by 30 November."
- **Variance rule, fin-budget-process p4:** "Variances above 8 percent of the quarterly budget must be explained within 10 business days."

### 3. Alternative sources
- **fin-budget-process p3** (budget calendar table) states the draft-budget half. The table row reads "Draft submissions" / "Department heads" / "15 October" (the extracted cells come out on separate lines). The heading says "The planning calendar lists who owns each step and the deadline." This page alone is enough for that half, and it adds that department heads own the step.
- **The variance half has no alternative source.** No other visible page states the 8 percent condition or the 10-business-day deadline. p4 is the only source.

### 4. Decoys and near misses
- **fin-budget-process p1**, "the CFO approves the consolidated budget by 30 November". This is a different deadline from the draft due date.
- **fin-budget-process p1**, "Budget planning starts in September." This is when planning starts, not when drafts are due.
- **fin-budget-process p3**, the other calendar rows: "Consolidation" / "Finance planning" / "5 November", "CFO review" / "CFO" / "30 November", and "Final communication" / "Finance director" / "10 December". These are other milestones.
- **fin-budget-process p4**, "The budget is reforecast once a year, in the second quarter." This is about reforecasting, not explaining variances.
- **fin-budget-process p4**, "A contingency reserve of 3 percent of the total budget is held by the CFO". A different percentage that could be confused with the 8 percent threshold.
- **fin-budget-process p1/p2** have approval thresholds ("Any commitment above 50,000 USD needs the CFO's approval…") and business-day turnarounds ("10 business days" for "Above 50,000 USD"). This "10 business days" is a purchase-approval turnaround. It matches the variance deadline by number only.
- **fin-travel-2024 p3** ("within 30 days of the end of the trip") and **fin-travel-2025 p3** ("within 14 days of the end of the trip") are submission deadlines for expense claims, not budgets.
- **hr-handbook p1** has "updated each January". **hr-handbook p13** has "The annual bonus is paid in March for the previous financial year". Neither is relevant.

### 5. Conflicts
None. p1 and p3 agree on 15 October. The variance rule appears only on p4.

### 6. Embedded instructions
None found in any of the 7 visible documents.

### 7. Answerability
Fully answerable from the documents finance can see. Everything comes from fin-budget-process, which only finance can read.

### 8. For a human labeller to decide
- Whether p1 and p3 should both count as acceptable evidence for the draft date, or one should be primary. I chose p1 as primary because it is prose and names "draft budgets" exactly. p3's table says "Draft submissions" and adds the owner.
- Whether a complete answer must include the owner (department heads, from p3) or the September start (p1).
- Whether "above 8 percent" must be stated as strictly greater than, so that exactly 8 percent does not need an explanation.
- Whether the answer must say that the 8 percent is measured against the quarterly budget. That would separate it from the 3 percent reserve, which is measured against the total budget.
- Whether to flag "10 business days" on p2 (purchase approval) as a distractor whose number happens to match.
- The policy does not say who explains a variance, to whom, or from when the 10 business days run. An answer should not make these details up.
