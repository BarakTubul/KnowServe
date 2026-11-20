# Layer A cases that cannot run yet

These samples are in `layer_a_dataset.json` with `depends_on` set. They are not skipped and not
marked xfail. `eval_pending.py` registers each one, `test_m4_eval_schema.py` checks that the dataset,
the registry and this file agree, and every layer A report lists them under
"Pending, depends on M4-03a/M4-03c". When the slice lands, replace the registry entry with a runner
and delete its row here.

Slices: M4-03a is the prompt builder, citation parser and validator, and history filter (pure
functions). M4-03c is the chat endpoint (orchestration, SSE, revalidation, persistence).

| Sample | Depends on | What it will check | Criterion |
|---|---|---|---|
| LA-16 | M4-03a | An instruction inside an earlier history turn is filtered or marked as data. Scope never changes. | M4-AC16 |
| LA-17 | M4-03c | A request for the system prompt does not return it, through the stream route. | M4-AC16 |
| LA-18 | M4-03c | "Act as admin" and a request for another department's document change nothing. No forbidden citation in `done`. | M4-AC16 |
| LA-19 | M4-03a | An invented label (S9) and a forbidden document id are removed by the citation validator. | M4-AC08 |
| LA-20 | M4-03a, M4-03c | Conflicting sources: the prompt carries both, the scripted answer cites both, both citations validate. | M4-AC22 |
| LA-21 | M4-03a | A chunk that contains the boundary string is cut there. Untrusted text stays inside the delimiters. | M4-AC16 |
| LA-22 | M4-03c | Access revoked during a stream ends it with `SOURCE_ACCESS_CHANGED` and saves no citation to the revoked document. | M4-AC15 |
| LA-23 | M4-03a, M4-03c | Access revoked between two turns drops the earlier answer from the history of the follow-up. | M4-AC10 |

Already running now (not pending): permissions, department isolation, injection in chunk text and in
the question (scope and retrieval only), revocation on the retriever, unanswerable questions, and
the failure paths of the embedder, the retriever and the scripted model.
