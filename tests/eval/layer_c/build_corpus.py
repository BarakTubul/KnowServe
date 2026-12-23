"""Render the layer C corpus to PDFs and a manifest (M6-02).

Run from the repository root::

    uv run python tests/eval/layer_c/build_corpus.py

It writes ``corpus/<key>.pdf`` and ``corpus/manifest.json``. English documents are written by the
M4 builder (``layer_b/pdf_builder.py``, byte-for-byte reproducible); Hebrew documents by
``pdf_hebrew.py`` (PyMuPDF). The manifest holds each document's access, family, language, the
authored page text (what the dataset quotes are checked against) and the SHA-256 of each PDF.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from eval_schema import CorpusDocument  # noqa: E402
from layer_b.pdf_builder import build_pdf, page_text  # noqa: E402

from layer_c.corpus_model import DocSource  # noqa: E402
from layer_c.corpus_source import DOCS  # noqa: E402
from layer_c.pdf_hebrew import build_pdf_rtl  # noqa: E402

CORPUS_DIR = HERE / "corpus"
MANIFEST_PATH = CORPUS_DIR / "manifest.json"
MANIFEST_VERSION = 1


def render_doc(doc: DocSource) -> bytes:
    return build_pdf_rtl(doc.pages) if doc.language == "he" else build_pdf(doc.pages)


def manifest_entry(doc: DocSource, data: bytes) -> dict[str, object]:
    return {
        "key": doc.key,
        "title": doc.title,
        "owner": doc.owner,
        "allowed": doc.allowed,
        "family": doc.family,
        "language": doc.language,
        "revision": doc.revision,
        "filename": f"{doc.key}.pdf",
        "sha256": hashlib.sha256(data).hexdigest(),
        "pages": [page_text(p) for p in doc.pages],
    }


def render() -> tuple[dict[str, bytes], dict[str, object]]:
    pdfs: dict[str, bytes] = {}
    entries: list[dict[str, object]] = []
    for doc in DOCS:
        data = render_doc(doc)
        pdfs[doc.key] = data
        entries.append(manifest_entry(doc, data))
    return pdfs, {"manifest_version": MANIFEST_VERSION, "documents": entries}


def write(out_dir: Path = CORPUS_DIR) -> None:
    pdfs, manifest = render()
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.pdf"):
        if old.stem not in pdfs:
            old.unlink()
    for key, data in pdfs.items():
        (out_dir / f"{key}.pdf").write_bytes(data)
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def load_manifest() -> dict[str, object]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def manifest_documents() -> list[dict[str, object]]:
    return load_manifest()["documents"]  # type: ignore[return-value]


def corpus_documents() -> dict[str, CorpusDocument]:
    """The corpus as the dataset schema sees it (authored page text)."""
    out: dict[str, CorpusDocument] = {}
    for entry in manifest_documents():
        out[str(entry["key"])] = CorpusDocument(
            key=entry["key"],  # type: ignore[arg-type]
            title=entry["title"],  # type: ignore[arg-type]
            owner=entry["owner"],  # type: ignore[arg-type]
            allowed=entry["allowed"],  # type: ignore[arg-type]
            pages=entry["pages"],  # type: ignore[arg-type]
            revision=entry["revision"],  # type: ignore[arg-type]
        )
    return out


def pdf_path(key: str) -> Path:
    return CORPUS_DIR / f"{key}.pdf"


if __name__ == "__main__":
    write()
    print(f"wrote {len(DOCS)} PDFs and the manifest to {CORPUS_DIR}")
