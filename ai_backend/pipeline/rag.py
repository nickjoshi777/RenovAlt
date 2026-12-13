"""Qdrant (embedded, local) + Ollama bge-m3 embeddings.

STEP 2 of the pipeline (chunk + embed + store) is INCREMENTAL:
  * every document gets a content hash (hash of its markdown + CHUNKER_VERSION)
  * a document already stored with the same hash is skipped (no re-chunking, no re-embedding)
  * a new or changed document has its old chunks deleted and is chunked + embedded again
  * a document that disappeared from knowledge/ has its chunks removed
Searching (every user request) only reads from Qdrant; it never chunks or embeds documents."""
import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx
from qdrant_client import QdrantClient
from qdrant_client.models import (Distance, FieldCondition, Filter, FilterSelector, MatchValue,
                                  PointStruct, VectorParams)

from pipeline.config import (COLLECTION, EMBED_DIM, EMBED_MODEL, KNOWLEDGE_DIR, OLLAMA_URL,
                             PARSED_DIR, QDRANT_PATH)
from pipeline.documents import REGISTRY

CHUNKER_VERSION = "v2"          # bump this if you change chunk_markdown(), to force a re-index
_client: QdrantClient | None = None
_SECTION_HEAD = re.compile(r"^(§|Art|\d+[\.\s]|[IVX]+\.)")


@dataclass
class SourceDoc:
    doc_id: str
    title: str
    jurisdiction: str
    doc_type: str
    md: str
    pages: dict

    @property
    def content_hash(self) -> str:
        return hashlib.sha1((CHUNKER_VERSION + self.md).encode("utf-8")).hexdigest()


def get_client() -> QdrantClient:
    global _client
    if _client is None:
        QDRANT_PATH.mkdir(parents=True, exist_ok=True)
        _client = QdrantClient(path=str(QDRANT_PATH))
    return _client


def embed(texts: list[str]) -> list[list[float]]:
    r = httpx.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": texts}, timeout=600)
    r.raise_for_status()
    return r.json()["embeddings"]


def chunk_markdown(md: str, max_chars: int = 1400) -> list[tuple[str, str]]:
    """Split markdown into (section_heading, text) pieces of roughly max_chars, never mid-line."""
    out: list[tuple[str, str]] = []
    heading, buf = "", ""

    def flush():
        nonlocal buf
        if len(buf.strip()) >= 60:
            out.append((heading, buf.strip()))
        buf = ""

    for line in md.splitlines():
        if line.startswith("#"):
            h = line.lstrip("# ").strip()
            if _SECTION_HEAD.match(h):
                flush()
                heading = h[:120]
            elif not heading:
                heading = h[:120]
            buf += line + "\n"
            continue
        if not line.strip():
            if len(buf) >= max_chars:
                flush()
            continue
        buf += line + "\n"
        if len(buf) >= max_chars * 1.6:
            flush()
    flush()
    return out


def _find_page(text: str, pages: dict) -> int | None:
    probe = next((ln for ln in text.splitlines() if len(ln.strip()) > 25), "")[:60]
    if not probe:
        return None
    for no, md in pages.items():
        if probe in md:
            return int(no)
    return None


def _load_pages(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def source_documents() -> list[SourceDoc]:
    """Everything that should be searchable: the registered documents + whatever is in knowledge/."""
    docs: list[SourceDoc] = []
    for d in REGISTRY:
        md_path = PARSED_DIR / f"{d.stem}.md"
        if not md_path.exists():
            print(f"  ! missing {md_path.name}, skipped")
            continue
        md = md_path.read_text(encoding="utf-8")
        if d.only_between:
            start, end = d.only_between
            i = md.find(start)
            if i != -1:
                md = md[i:]
                j = md.find(end)
                md = md[:j] if j != -1 else md
        docs.append(SourceDoc(d.doc_id, d.title, d.jurisdiction, d.doc_type, md,
                              _load_pages(PARSED_DIR / f"{d.stem}.pages.json")))

    # New documents: knowledge/<name>.md (+ <name>.pages.json). A PDF is searchable only after parse_pdfs.py.
    # Name starting with "hessen" -> tagged Hessian; anything else -> federal.
    for f in sorted(KNOWLEDGE_DIR.glob("*.pdf")) + sorted(KNOWLEDGE_DIR.glob("*.md")):
        if f.suffix == ".pdf" and f.with_suffix(".md").exists():
            continue                                   # its parsed .md is picked up below
        if f.suffix == ".pdf":
            print(f"  ! {f.name} not parsed yet: run parse_pdfs.py (Docling) first, skipped")
            continue
        juris = "hessen" if f.stem.lower().startswith("hessen") else "federal"
        docs.append(SourceDoc(f.stem, f.stem.replace("_", " "), juris, "knowledge",
                              f.read_text(encoding="utf-8"), _load_pages(f.with_suffix(".pages.json"))))
    return docs


def _ensure_collection() -> None:
    c = get_client()
    if not c.collection_exists(COLLECTION):
        c.create_collection(COLLECTION, vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE))


def _stored_hashes() -> dict[str, str]:
    """doc_id -> content hash currently stored in Qdrant."""
    out: dict[str, str] = {}
    offset = None
    while True:
        pts, offset = get_client().scroll(COLLECTION, limit=512, offset=offset, with_payload=["doc_id", "doc_hash"])
        for p in pts:
            out[p.payload["doc_id"]] = p.payload.get("doc_hash", "")
        if offset is None:
            return out


def _delete_doc(doc_id: str) -> None:
    get_client().delete(COLLECTION, points_selector=FilterSelector(
        filter=Filter(must=[FieldCondition(key="doc_id", match=MatchValue(value=doc_id))])))


def build_index(force: bool = False, batch: int = 16) -> dict:
    """Incremental indexing. Returns {'added': [...], 'updated': [...], 'skipped': [...], 'removed': [...]}."""
    client = get_client()
    if force and client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    _ensure_collection()
    stored = _stored_hashes()
    docs = source_documents()
    report = {"added": [], "updated": [], "skipped": [], "removed": []}

    for gone in set(stored) - {d.doc_id for d in docs}:
        _delete_doc(gone)
        report["removed"].append(gone)

    for d in docs:
        if stored.get(d.doc_id) == d.content_hash:
            report["skipped"].append(d.doc_id)
            continue
        if d.doc_id in stored:
            _delete_doc(d.doc_id)
            report["updated"].append(d.doc_id)
        else:
            report["added"].append(d.doc_id)
        chunks = chunk_markdown(d.md)
        print(f"  {d.doc_id}: {len(chunks)} chunks -> embedding", flush=True)
        for i in range(0, len(chunks), batch):
            part = chunks[i:i + batch]
            vecs = embed([t for _, t in part])
            client.upsert(COLLECTION, points=[
                PointStruct(
                    id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{d.doc_id}|{i + k}")),
                    vector=v,
                    payload={"doc_id": d.doc_id, "doc_hash": d.content_hash, "title": d.title,
                             "jurisdiction": d.jurisdiction, "doc_type": d.doc_type, "section": section,
                             "page": _find_page(text, d.pages), "text": text})
                for k, ((section, text), v) in enumerate(zip(part, vecs))])
    return report


def index_size() -> int:
    c = get_client()
    return c.count(COLLECTION).count if c.collection_exists(COLLECTION) else 0


def search(query: str, k: int = 6, jurisdiction: str | None = None) -> list[dict]:
    flt = (Filter(must=[FieldCondition(key="jurisdiction", match=MatchValue(value=jurisdiction))])
           if jurisdiction else None)
    hits = get_client().query_points(COLLECTION, query=embed([query])[0], limit=k, query_filter=flt).points
    return [{**h.payload, "score": round(h.score, 3)} for h in hits]
