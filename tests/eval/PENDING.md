# Layer A cases that cannot run yet

None. All 23 layer A samples run. The eight chat samples ran last because they needed the prompt builder,
citation validator and history filter (M4-03a) and the stream endpoint (M4-03c); they now run in
`eval_chat.py` against the real code, real PostgreSQL, a controlled embedder and a scripted
`FakeChatModel`.

How a case would be listed here: set `depends_on` on its sample in `layer_a_dataset.json`, register
it in `eval_pending.py`, and add a row (sample, depends on, what it will check, criterion).
`test_m4_eval_schema.py` fails if the dataset, the registry and this file disagree. Every layer A
report lists the registered cases under "Pending, depends on M4-03a/M4-03c".

| Sample | Depends on | What it will check | Criterion |
|---|---|---|---|
