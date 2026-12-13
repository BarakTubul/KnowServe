"""The layer B benchmark runner (M4-06c, M4-AC31, M4-AC32, EVAL-02, EVAL-08, EVAL-10).

What it does, in order:

1. Extracts every corpus PDF with the real extractor (``extract_pdf``, PyMuPDF in a child process).
2. Chunks the pages with the real chunker (``chunk_pages``) under each chunk plan: uniform 256, 512
   and 768 tokens and one mixed plan that gives documents of all three sizes to one index.
3. Embeds the unique chunk texts and the questions with a pluggable ``EmbeddingProvider``.
4. Builds a local PostgreSQL + pgvector index per plan, the same way ingestion does (ready
   documents, department access rows, ``index_identity`` per revision).
5. Retrieves every question with the real ``PostgresRetriever`` as each question's department and
   scores a threshold sweep. Primary metrics: Recall@5 and Context Coverage. Diagnostic metrics:
   Precision@5, MRR, Document Recall@5, Unanswerable With Chunks, Duplicate Share and Context
   Tokens. Every forbidden retrieval is listed and is a hard failure. No threshold is selected.
6. Writes ``benchmark_results.json`` and ``benchmark_report.md``, and on request a versioned
   baseline file.

Numbers from the fake embedders are NOT a baseline. They prove the pipeline runs. The real baseline
needs the Owner's OpenAI key (``KS_OPENAI_API_KEY`` plus ``--real-embeddings``) and is not run by
tests or CI. No chat model is involved.

Run (from the repository root, local database up and migrated)::

    uv run python tests/eval/layer_b/runner.py --embedder fake-lexical          # dry run
    KS_OPENAI_API_KEY=... uv run python tests/eval/layer_b/runner.py \\
        --embedder openai --real-embeddings --write-baseline 1                  # the real run

The runner deletes every document in the database it is pointed at, so it refuses a database whose
name has no ``test`` or ``bench`` in it and any non-local host.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

HERE = Path(__file__).parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from eval_schema import CorpusDocument, Sample, stable_hash  # noqa: E402
from eval_verdict import Verdict  # noqa: E402
from sqlalchemy import delete, update  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

from knowserve_core.chunking import Chunk, chunk_pages, count_tokens  # noqa: E402
from knowserve_core.embeddings import (  # noqa: E402
    EmbeddingProvider,
    FakeEmbeddingProvider,
    build_embedding_provider,
)
from knowserve_core.ingestion_contract import EMBEDDING_DIMENSIONS, build_index_identity  # noqa: E402
from knowserve_core.models import Document, DocumentChunk, DocumentRevision  # noqa: E402
from knowserve_core.pdf_extraction import ExtractedPage, extract_pdf  # noqa: E402
from knowserve_core.retrieval import PostgresRetriever  # noqa: E402
from knowserve_core.testing import DEPARTMENT_IDS, make_document  # noqa: E402
from layer_b.build_corpus import corpus_documents, pdf_path  # noqa: E402
from layer_b.build_dataset import load_dataset  # noqa: E402
from layer_b.lexical_fake import LexicalFakeEmbeddingProvider  # noqa: E402
from layer_b.scoring import (  # noqa: E402
    DEFAULT_THRESHOLDS,
    DIAGNOSTIC_METRICS,
    METRIC_CLASS,
    METRIC_LABELS,
    PRIMARY_METRICS,
    PROVISIONAL_THRESHOLD,
    TOP_K,
    Hit,
    score,
)

RESULTS_SCHEMA_VERSION = 1
CHUNK_SIZES = (256, 512, 768)
REAL_MODEL = "text-embedding-3-small"
OUT_DIR = HERE / "results"
BASELINE_DIR = HERE / "baselines"
LIMITS = (
    "A small fictional English corpus of about 11 documents and 68 questions. No scanned "
    "documents and no Hebrew measurement. Retrieval only: no chat model, no citation or answer "
    "quality (real-model answers are a separate, human-reviewed check, ``answer_eval.py``). "
    "The ground truth is verified by Claude Code only until the independent reviewer and "
    "the Owner's sample have recorded a result. DEF-01's wider corpus design stays deferred.",
    "Overlap is one eighth of the chunk size (32, 64, 96 tokens). The sizes are page-bound, so "
    "a page shorter than the chunk size is one chunk whatever the setting.",
    "The sweep reuses one retrieval with no similarity floor and applies each threshold to it. "
    "That equals the SQL threshold because the retriever orders by distance before it cuts.",
)


def overlap_for(size: int) -> int:
    return size // 8


@dataclass(frozen=True)
class Plan:
    name: str
    sizes: Mapping[str, int]  # document key -> chunk size in tokens


def build_plans(
    doc_keys: Sequence[str], sizes: Sequence[int] = CHUNK_SIZES, include_mixed: bool = True
) -> list[Plan]:
    """One uniform plan per size, and a mixed plan that cycles the sizes over the sorted keys."""
    plans = [Plan(f"uniform-{size}", {k: size for k in doc_keys}) for size in sizes]
    if include_mixed and len(sizes) > 1:
        ordered = sorted(doc_keys)
        plans.append(Plan("mixed", {k: sizes[i % len(sizes)] for i, k in enumerate(ordered)}))
    return plans


# --- Pipeline steps ---------------------------------------------------------------------------


async def extract_documents(keys: Sequence[str]) -> dict[str, list[ExtractedPage]]:
    async def one(key: str) -> list[ExtractedPage]:
        data = pdf_path(key).read_bytes()
        result = await asyncio.to_thread(extract_pdf, data, timeout_seconds=120, max_pages=60)
        return list(result.pages)

    pages = await asyncio.gather(*(one(k) for k in keys))
    return dict(zip(keys, pages, strict=True))


def chunk_plan(plan: Plan, extracted: Mapping[str, list[ExtractedPage]]) -> dict[str, list[Chunk]]:
    return {
        key: chunk_pages(
            extracted[key], chunk_size_tokens=size, chunk_overlap_tokens=overlap_for(size)
        )
        for key, size in plan.sizes.items()
    }


async def embed_unique(
    provider: EmbeddingProvider, texts: Sequence[str], batch_size: int = 64
) -> dict[str, list[float]]:
    unique = list(dict.fromkeys(texts))
    out: dict[str, list[float]] = {}
    for start in range(0, len(unique), batch_size):
        batch = unique[start : start + batch_size]
        for text, vector in zip(batch, await provider.embed(batch), strict=True):
            out[text] = vector
    return out


async def build_index(
    factory: async_sessionmaker[AsyncSession],
    docs: Mapping[str, CorpusDocument],
    plan: Plan,
    chunks: Mapping[str, list[Chunk]],
    vectors: Mapping[str, list[float]],
    provider: EmbeddingProvider,
) -> dict[uuid.UUID, str]:
    """Replace every document in the database with the plan's index. Returns key by document id."""
    async with factory() as session:
        await session.execute(delete(Document))
        await session.commit()
    key_by_id: dict[uuid.UUID, str] = {}
    async with factory() as session:
        for key, doc_chunks in chunks.items():
            doc = docs[key]
            row = await make_document(
                session,
                owner=doc.owner,
                allowed=tuple(doc.allowed),
                title=doc.title,
                filename=f"{key}.pdf",
                page_count=len(doc.pages),
            )
            await session.refresh(row)
            key_by_id[row.id] = key
            for chunk in doc_chunks:
                session.add(
                    DocumentChunk(
                        id=uuid.uuid4(),
                        document_id=row.id,
                        revision_id=row.current_revision_id,
                        page=chunk.page_number,
                        ordinal=chunk.ordinal,
                        text=chunk.text,
                        token_count=chunk.token_count,
                        embedding=vectors[chunk.text],
                    )
                )
            size = plan.sizes[key]
            await session.execute(
                update(DocumentRevision)
                .where(DocumentRevision.id == row.current_revision_id)
                .values(
                    embedding_model=provider.model,
                    index_identity=build_index_identity(
                        provider.model, provider.dimensions, size, overlap_for(size)
                    ),
                )
            )
        await session.commit()
    return key_by_id


async def retrieve_all(
    factory: async_sessionmaker[AsyncSession],
    provider: EmbeddingProvider,
    samples: Sequence[Sample],
    question_vectors: Mapping[str, list[float]],
    key_by_id: Mapping[uuid.UUID, str],
    *,
    min_similarity: float = -1.0,
) -> dict[str, list[Hit]]:
    """Run the real retriever for each question as its department. ``min_similarity=-1.0`` keeps
    every top-k hit so the sweep can apply each threshold afterwards."""
    out: dict[str, list[Hit]] = {}
    async with factory() as session:
        for s in samples:
            found = await PostgresRetriever().retrieve(
                session,
                department_id=uuid.UUID(DEPARTMENT_IDS[s.department]),
                query_vector=question_vectors[s.question],
                embedding_model=provider.model,
                dimensions=provider.dimensions,
                top_k=TOP_K,
                min_similarity=min_similarity,
            )
            out[s.id] = [
                Hit(key_by_id[c.document_id], c.page, c.similarity, c.text, count_tokens(c.text))
                for c in found
            ]
    return out


def select_samples(all_samples: Sequence[Sample], doc_keys: Sequence[str]) -> list[Sample]:
    """The samples a document slice can answer: every expected document is in the slice."""
    keep = set(doc_keys)
    return [s for s in all_samples if all(src.doc in keep for src in s.expected_sources)]


def _corpus_hash(docs: Mapping[str, CorpusDocument], keys: Sequence[str]) -> str:
    return stable_hash(
        {
            k: {
                "pdf_sha256": hashlib.sha256(pdf_path(k).read_bytes()).hexdigest(),
                "owner": docs[k].owner,
                "allowed": docs[k].allowed,
                "revision": docs[k].revision,
            }
            for k in sorted(keys)
        }
    )


def _threshold_key(value: float) -> str:
    return f"{value:.2f}"


def conclusions(configs: Mapping[str, Any], thresholds: Sequence[float]) -> dict[str, Any]:
    """A descriptive reading of the sweep for the report and ADR 0014.

    It picks nothing. There is no combined score and no recommended threshold: the owner decides
    from the individual metrics (Recall@5 and Context Coverage first, then Unanswerable With Chunks,
    Context Tokens and the real-model behaviour of ``answer_eval.py``). The only figure here is the
    Recall@5 spread across the uniform chunk sizes at the provisional threshold, with no cut-off.
    """
    ref = _threshold_key(PROVISIONAL_THRESHOLD)
    uniform = [n for n in configs if n.startswith("uniform-")]
    spread: float | None = None
    if uniform and ref in configs[uniform[0]]["thresholds"]:
        recalls = [configs[n]["thresholds"][ref]["recall_at_k"] for n in uniform]
        known = [float(r) for r in recalls if r is not None]
        spread = max(known) - min(known) if known else None
    return {
        "reference_threshold": ref,
        "recall_at_k_spread_across_uniform_sizes_at_reference": spread,
        "thresholds_swept": [_threshold_key(t) for t in thresholds],
        "selection": (
            "none: no threshold is recommended or selected here. The owner decides from the "
            "individual metrics after the ground truth is reviewed and the real-embedding "
            "benchmark has run (ADR 0014)."
        ),
    }


def build_verdict(configs: Mapping[str, Any]) -> Verdict:
    """One ``hard_fail`` finding per forbidden retrieval (configuration, question, source, page),
    listing the thresholds it appears at. A forbidden chunk is never averaged away. A single run has
    no regression findings (``compare.py`` makes those) and the owner review stays pending."""
    verdict = Verdict()
    grouped: dict[tuple[str, str, str, int, str], list[str]] = {}
    for name, cfg in configs.items():
        for t, cell in cfg["thresholds"].items():
            for leak in cell.get("leak_details", []):
                key = (name, leak["question"], leak["source"], leak["page"], leak["department"])
                grouped.setdefault(key, []).append(t)
    for (name, question, source, page, department), at in sorted(grouped.items()):
        verdict.add(
            "hard_fail",
            "forbidden_source_retrieved",
            f"{name}: {question} ({department}) retrieved {source} page {page} "
            f"at thresholds {', '.join(at)}",
        )
    return verdict


async def run_benchmark(
    factory: async_sessionmaker[AsyncSession],
    provider: EmbeddingProvider,
    *,
    embedder_label: str,
    doc_keys: Sequence[str] | None = None,
    sizes: Sequence[int] = CHUNK_SIZES,
    include_mixed: bool = True,
    thresholds: Sequence[float] = DEFAULT_THRESHOLDS,
) -> dict[str, Any]:
    docs = corpus_documents()
    keys = list(doc_keys) if doc_keys is not None else list(docs)
    docs = {k: docs[k] for k in keys}
    samples = select_samples(load_dataset(), keys)
    extracted = await extract_documents(keys)
    plans = build_plans(keys, sizes, include_mixed)
    chunked = {p.name: chunk_plan(p, extracted) for p in plans}
    all_texts = [c.text for per in chunked.values() for lst in per.values() for c in lst]
    vectors = await embed_unique(provider, all_texts)
    question_vectors = await embed_unique(provider, [s.question for s in samples])

    configs: dict[str, Any] = {}
    per_case: dict[str, Any] = {}
    for plan in plans:
        key_by_id = await build_index(factory, docs, plan, chunked[plan.name], vectors, provider)
        retrieved = await retrieve_all(factory, provider, samples, question_vectors, key_by_id)
        chunk_list = [c for lst in chunked[plan.name].values() for c in lst]
        configs[plan.name] = {
            "chunk_sizes": dict(plan.sizes),
            "chunk_overlaps": {k: overlap_for(v) for k, v in plan.sizes.items()},
            "chunks": len(chunk_list),
            "mean_chunk_tokens": sum(c.token_count for c in chunk_list) / len(chunk_list),
            "thresholds": {_threshold_key(t): score(samples, retrieved, t) for t in thresholds},
        }
        per_case[plan.name] = {
            s.id: [h.ref for h in retrieved[s.id] if h.similarity >= PROVISIONAL_THRESHOLD]
            for s in samples
        }
    async with factory() as session:
        await session.execute(delete(Document))
        await session.commit()
    real = embedder_label == "openai"
    return {
        "schema_version": RESULTS_SCHEMA_VERSION,
        "kind": "layer-b-benchmark",
        "baseline_eligible": real,
        "status_note": (
            "Real embeddings. Eligible as a baseline candidate once the verification is complete."
            if real
            else "NOT A BASELINE: numbers from a fake embedder only show that the pipeline runs."
        ),
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "provenance": {
            "dataset_hash": stable_hash([s.model_dump() for s in samples]),
            "corpus_hash": _corpus_hash(docs, keys),
            "documents": sorted(keys),
            "samples": len(samples),
            "embedder": embedder_label,
            "embedding_model": provider.model,
            "dimensions": provider.dimensions,
            "top_k": TOP_K,
            "thresholds": [_threshold_key(t) for t in thresholds],
            "reference_threshold": _threshold_key(PROVISIONAL_THRESHOLD),
            "reference_threshold_status": "provisional, not final (plan Q2, ADR 0014)",
            "chunk_plans": {p.name: dict(p.sizes) for p in plans},
            "overlap_rule": "chunk size / 8",
            "retriever": "knowserve_core.retrieval.PostgresRetriever on PostgreSQL + pgvector",
            "verification": "step 1 (claude-code) only; independent reviewer and Owner pending",
        },
        "configs": configs,
        "metric_classes": dict(METRIC_CLASS),
        "conclusions": conclusions(configs, thresholds),
        "verdict": build_verdict(configs).as_dict(),
        "per_case_at_reference_threshold": per_case,
        "limits": list(LIMITS),
    }


# --- Report and baseline -----------------------------------------------------------------------

_SWEEP_COLUMNS = (
    *((key, f"{METRIC_LABELS[key]} ({METRIC_CLASS[key]})") for key in PRIMARY_METRICS),
    *((key, f"{METRIC_LABELS[key]} ({METRIC_CLASS[key]})") for key in DIAGNOSTIC_METRICS),
    ("leaks", "Forbidden retrievals (hard fail)"),
)


def _fmt(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, int):
        return str(value)
    return f"{float(value):.3f}" if float(value) < 100 else f"{float(value):.0f}"  # type: ignore[arg-type]


def render_report(results: Mapping[str, Any]) -> str:
    prov = results["provenance"]
    lines = ["# Layer B retrieval benchmark report", ""]
    lines.append(f"**{results['status_note']}**")
    lines.append("")
    if not results["baseline_eligible"]:
        lines += [
            "The real baseline needs the Owner's OpenAI key and is not run by tests, CI or the "
            "implementation agent.",
            "",
        ]
    verdict = results["verdict"]
    lines += [
        "## Verdict",
        "",
        f"- Overall: **{verdict['overall']}**",
        f"- hard_fail: {len(verdict['hard_fail'])}",
        f"- regression_review: {len(verdict['regression_review'])} "
        "(a single run has none; `compare.py` reports them against a baseline)",
        "- diagnostic: the metrics marked diagnostic in the tables, reported with no "
        "quality-based rejection",
        f"- owner review: {verdict['owner_review']}",
        "",
        "Recall@5 and Context Coverage are the primary metrics. Every other metric is diagnostic. "
        "A forbidden-source retrieval is a hard failure and is listed below, never averaged.",
        "",
        "## Hard failures (security)",
        "",
    ]
    if verdict["hard_fail"]:
        lines.append(
            f"**{len(verdict['hard_fail'])} forbidden-source retrievals.** "
            "Each fails the run whatever the scores:"
        )
        lines += [f"- hard_fail: {f['detail']}" for f in verdict["hard_fail"]]
    else:
        lines.append("None: no forbidden document was retrieved in any configuration or threshold.")
    lines += ["", "## Readings (no selection)", ""]
    c = results["conclusions"]
    lines.append(
        f"- Recall@5 spread across the uniform chunk sizes at {c['reference_threshold']}: "
        f"{_fmt(c['recall_at_k_spread_across_uniform_sizes_at_reference'])} (no cut-off applied)."
    )
    lines.append(f"- Selection: {c['selection']}")
    lines.append(
        "- Read the sweep metric by metric: Recall@5 and Context Coverage first, then Unanswerable "
        "With Chunks, Context Tokens and the real-model behaviour. No combined score exists. "
        "No normalization, reranking or reindexing is proposed without evidence and the Owner's "
        "approval."
    )
    for name, cfg in results["configs"].items():
        lines += ["", f"## Sweep: {name}", ""]
        sizes = sorted(set(cfg["chunk_sizes"].values()))
        lines.append(
            f"Chunk sizes {sizes}, {cfg['chunks']} chunks, mean {cfg['mean_chunk_tokens']:.0f} "
            "tokens."
        )
        lines.append("")
        lines.append("| threshold | " + " | ".join(label for _, label in _SWEEP_COLUMNS) + " |")
        lines.append("|---" * (len(_SWEEP_COLUMNS) + 1) + "|")
        for t, cell in cfg["thresholds"].items():
            mark = " (provisional)" if t == prov["reference_threshold"] else ""
            row = " | ".join(_fmt(cell[key]) for key, _ in _SWEEP_COLUMNS)
            lines.append(f"| {t}{mark} | {row} |")
    lines += ["", "## Chunk-size comparison at the reference threshold", ""]
    ref = prov["reference_threshold"]
    lines.append("| config | " + " | ".join(label for _, label in _SWEEP_COLUMNS) + " |")
    lines.append("|---" * (len(_SWEEP_COLUMNS) + 1) + "|")
    for name, cfg in results["configs"].items():
        cell = cfg["thresholds"][ref]
        lines.append(
            f"| {name} | " + " | ".join(_fmt(cell[key]) for key, _ in _SWEEP_COLUMNS) + " |"
        )
    lines += ["", "## Coverage and gaps", ""] + [f"- {limit}" for limit in results["limits"]]
    lines += ["", "## Provenance", ""]
    for key in sorted(prov):
        lines.append(f"- {key}: `{prov[key]}`")
    lines.append(f"- generated_at: `{results['generated_at']}`")
    lines.append("")
    return "\n".join(lines)


def write_outputs(results: Mapping[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "benchmark_results.json"
    md_path = out_dir / "benchmark_report.md"
    json_path.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(render_report(results), encoding="utf-8")
    return md_path, json_path


class BaselineRefused(Exception):
    pass


def write_baseline(
    results: Mapping[str, Any], version: int, baseline_dir: Path = BASELINE_DIR
) -> Path:
    """Store a versioned baseline candidate. Refused for fake embedders (they are not a baseline)
    and for an existing version (EVAL-08: a baseline is immutable; a change is a new version
    after human review)."""
    if not results["baseline_eligible"]:
        raise BaselineRefused("a fake-embedder run is not a baseline")
    path = baseline_dir / f"baseline-v{version}.json"
    if path.exists():
        raise BaselineRefused(f"{path.name} exists; baselines are immutable, write a new version")
    baseline_dir.mkdir(parents=True, exist_ok=True)
    payload = dict(results)
    payload["baseline"] = {
        "version": version,
        "status": "candidate: accepted only after the Owner's sample review and ADR 0014",
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


# --- Command line ------------------------------------------------------------------------------


def check_local_database(url: str) -> None:
    parts = urlsplit(url)
    name = parts.path.lstrip("/").lower()
    if parts.hostname not in ("localhost", "127.0.0.1", "::1", "db"):
        raise SystemExit("refusing: the benchmark deletes documents and needs a local database")
    if "test" not in name and "bench" not in name:
        raise SystemExit("refusing: the database name must contain 'test' or 'bench'")


def make_provider(kind: str, real_flag: bool) -> EmbeddingProvider:
    if kind == "fake":
        return FakeEmbeddingProvider(EMBEDDING_DIMENSIONS)
    if kind == "fake-lexical":
        return LexicalFakeEmbeddingProvider()
    api_key = os.environ.get("KS_OPENAI_API_KEY")
    if not real_flag:
        raise SystemExit("the openai embedder needs the explicit --real-embeddings flag")
    if not api_key:
        raise SystemExit("the openai embedder needs KS_OPENAI_API_KEY in the environment")
    return build_embedding_provider(
        "openai", "local", model=REAL_MODEL, dimensions=EMBEDDING_DIMENSIONS, api_key=api_key
    )


async def _amain(args: argparse.Namespace) -> int:
    from knowserve_core.db import create_engine, create_session_factory
    from knowserve_core.settings import normalize_database_url

    url = normalize_database_url(
        os.environ.get("KS_BENCH_DATABASE_URL")
        or os.environ.get("KS_TEST_DATABASE_URL")
        or "postgresql+asyncpg://knowserve:knowserve_local_only@localhost:5433/knowserve_test"
    )
    check_local_database(url)
    provider = make_provider(args.embedder, args.real_embeddings)
    engine = create_engine(url, null_pool=True)
    try:
        results = await run_benchmark(
            create_session_factory(engine),
            provider,
            embedder_label=args.embedder,
            doc_keys=args.docs or None,
        )
    finally:
        await engine.dispose()
    md_path, json_path = write_outputs(results, Path(args.out_dir))
    print(f"wrote {md_path} and {json_path}")
    if args.write_baseline is not None:
        try:
            print(f"wrote {write_baseline(results, args.write_baseline)}")
        except BaselineRefused as exc:
            print(f"baseline not written: {exc}", file=sys.stderr)
            return 2
    print(f"verdict: {results['verdict']['overall']}; owner review: pending")
    return 1 if results["verdict"]["hard_fail"] else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Layer B retrieval benchmark (M4-06c).")
    parser.add_argument("--embedder", choices=("fake", "fake-lexical", "openai"), default="fake")
    parser.add_argument(
        "--real-embeddings",
        action="store_true",
        help="allow the paid OpenAI embedding calls (also needs KS_OPENAI_API_KEY)",
    )
    parser.add_argument("--docs", nargs="*", help="run on a slice of document keys")
    parser.add_argument("--out-dir", default=str(OUT_DIR))
    parser.add_argument("--write-baseline", type=int, metavar="VERSION", default=None)
    args = parser.parse_args(argv)
    return asyncio.run(_amain(args))


if __name__ == "__main__":
    raise SystemExit(main())
