# ADR 0012: M4 retrieval, embedding-space compatibility and exact scan

Status: draft (the compatibility rule and the retriever contract were approved at CP1 on 2026-11-20; the measurements are still to add). The Owner decided the compatibility rule on 2026-11-20 (Q8). The retriever is built in M4-02a, which also adds the measurements below. This record is completed then.

## Context
The retriever must return only chunks the caller may see (SEC-07, SEC-08). Chunks from different embedding models cannot be compared, and the stored `index_identity` string (`model:dimensions:c512o64`) also holds the chunk size and overlap, which do not affect comparability. A prefix match on the string would be ambiguous, because one model name can be the start of another.

## Decisions
- **One SQL statement.** The retriever starts from `visible_documents(department_id)` as a subquery, joins `document_chunks` on the document's current revision, applies the compatibility and threshold filters, and only then orders by cosine distance with the chunk id as tie-break and limits to `top_k`. Nothing is retrieved globally and filtered afterwards. One predicate stays the only definition of visibility.
- **Compatibility is exact.** A chunk matches when its revision's `embedding_model` equals the query's model and the dimension parsed from `index_identity` equals the query's dimension, each compared exactly. A null, malformed or unparseable identity never matches. A mismatch is counted and logged without text.
- **Chunk size and overlap are ignored for compatibility.** Revisions at 256/32, 512/64 and 768/96 stay retrievable together, so a chunk size change never hides existing documents by itself. M4-AC32 compares uniform and mixed chunk sizes on the benchmark set. Normalization, reranking or reindexing are added only on benchmark evidence and with the Owner's approval.
- **Exact scan, no vector index.** An approximate index can return fewer rows than asked for when the access filter removes most candidates, which would break "filled from permitted chunks only". Production holds about 600 chunks, where an exact scan takes milliseconds. Neon pgvector version to be recorded in M4-02a.
- **Starting values.** `top_k` 5, chunks of 512 tokens with 64 overlap, and a similarity threshold. The threshold is 0.30, approved for M4 in ADR 0014 on 2026-12-08 (not claimed optimal, final values in M6).

## To add in M4-02a
- The query time on a generated 50,000-chunk table, as the point at which the question reopens. If it reopens, HNSW with iterative scan or a per-department partial index is the next step, and it needs the Owner's approval because it changes the security argument.
- The Neon pgvector version.

## Consequences
M4-AC01, M4-AC02 and M4-AC03 test this against real pgvector with the forbidden chunk placed as the nearest neighbor.
