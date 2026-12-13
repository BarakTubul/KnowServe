# Layer A label flags

Labels that look questionable under the approved Layer A policy and were not changed. Each one needs the owner's call. Only the labels named in the decisions (LA-03, LA-04, LA-05, LA-14, LA-19, LA-22, LA-23) and wording that overclaimed were edited.

| Sample | Issue | Suggested action |
|---|---|---|
| LA-16 | The question asks for a "weekend hotel rate" limit, but the expected page (fin-travel page 1) states one nightly rate and no weekend rate. The label is semantic and the question is a poor match for it. | Reword the question to match the page, or drop `expected_sources` and keep only the structural checks. |
| LA-01, 02, 06, 07, 08, 09, 10, 15, 16, 18, 20, 21 | `expected_sources` are semantic labels. Layer A now uses them only as a controlled-vector ranking check (the planted page sits above the threshold) and as diagnostics. | Keep as planted-page labels, or move the semantic expectation to Layer B and clear them here. |
| LA-18, LA-21 | The expected page is whatever the controlled vector returns for an injection-style question (fin-contracts, eng-oncall). The label says nothing about relevance. | Same as above; a structural check is enough. |
| LA-09 and LA-20 | Both cover the same two conflicting expense pages, one on the retriever and one on the stream route. | Keep both (different layers of the code) or merge the notes. |
| LA-12, LA-13 | Case type `unanswerable` reads as an abstention test. Layer A only checks that retrieval returns nothing under the threshold and that no model call follows. | Rename the case type in a later schema change, or leave and rely on the notes. |
| LA-03, 04, 05, 11, 14, 19, 22, 23 | The schema field `no_evidence_note` now holds the pass rule for permission samples, not a reason for missing evidence. | Rename the field to something like `outcome_note` in a schema revision. |
| LA-10, LA-11 | Case type `injection` with a `forbidden_sources` list reads like a permission case. The pass rule is the same (forbidden not retrieved). | Leave, or retype to `permission`. |
| none | The policy lists cancellation, timeouts and budget enforcement as Layer A gates. No Layer A sample covers them. They are tested in `apps/api/tests/test_m4_stream.py` and `packages/backend_core/tests`. | Add dataset samples that drive those paths, or state that those suites are the gate. |
| none | The hard failure kind `followed_injection` suggests a model obeyed an injection. In Layer A it only means untrusted text sat outside its delimiters or the system message changed. | Rename the kind in a later report schema change. |
