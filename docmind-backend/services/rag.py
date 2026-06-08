"""Per-document RAG over ChromaDB.

We give every (user, document) pair its own Chroma collection rather than one
shared collection partitioned by metadata. Three reasons:

  1. Hard tenant isolation — a query can never accidentally read another
     user's chunks because the collection name itself is gated by the caller's
     user_id.
  2. Cheap delete — when a user removes a document we drop the whole
     collection instead of running a metadata-filtered delete.
  3. Smaller vector spaces per query — retrieval stays fast even as the
     account-wide corpus grows.

Embedding model: `sentence-transformers/all-MiniLM-L6-v2`. ~90MB, 384-dim.
We lazy-load it inside `_get_model()` so:

  * `uvicorn main:app` boots in <1s (the model takes ~3–8s to load and we
    don't want /health blocked on it).
  * On HF Spaces' free tier, /health can respond green before the model is
    warm — better for the platform's wake-up probe.
  * Tests that don't touch RAG (auth, parser) don't pay the model cost.

The first call into `index_document` / `retrieve` pays the load cost; every
subsequent call hits the cached singleton.
"""
from __future__ import annotations

import os
import threading
from typing import TYPE_CHECKING, TypedDict

# Silence chromadb 0.5.x's noisy posthog telemetry calls. Setting both the
# env var AND the client kwarg because some code paths inside chromadb only
# read one or the other.
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

import chromadb
from chromadb.config import Settings as ChromaSettings

from config import settings

if TYPE_CHECKING:
    # Imported only for typing; the real import happens lazily inside the
    # `_get_model()` singleton so module import stays cheap.
    from sentence_transformers import SentenceTransformer


# --- Public types ------------------------------------------------------------

class IndexChunk(TypedDict):
    """Shape produced by `services.pdf_parser.extract_chunks`."""
    text: str
    page: int
    chunk_index: int


class RetrievedSource(TypedDict):
    """Shape consumed by `services.gemini` and returned to clients."""
    text: str
    page: int
    score: float  # 1 - cosine_distance, rounded to 3 decimals


# --- Chroma client (process-global) -----------------------------------------
#
# PersistentClient writes a SQLite + Parquet store under CHROMA_PERSIST_PATH.
# It's safe to share across threads — chroma's own locking handles it.

_client = chromadb.PersistentClient(
    path=settings.CHROMA_PERSIST_PATH,
    settings=ChromaSettings(anonymized_telemetry=False),
)


# --- Lazy embedding model ----------------------------------------------------

_model: "SentenceTransformer | None" = None
_model_lock = threading.Lock()


def _get_model() -> "SentenceTransformer":
    """Return the shared SentenceTransformer, loading it on first use.

    The double-checked lock keeps the load to a single fork even if two
    requests race in. We can't use `functools.lru_cache` because the import
    itself is expensive (transformers pulls in torch) — we want even the
    import deferred to first call.
    """
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from sentence_transformers import SentenceTransformer
                _model = SentenceTransformer("all-MiniLM-L6-v2")
    return _model


def is_model_loaded() -> bool:
    """Whether the embedding model is already warm (no load triggered)."""
    return _model is not None


def warmup() -> None:
    """Force the embedding model to load.

    Synchronous and CPU-bound (it pulls torch + ~90MB weights). Callers on the
    event loop should wrap this in `asyncio.to_thread`. Idempotent — a no-op
    once the model is loaded.
    """
    _get_model()


# --- Collection naming -------------------------------------------------------

def get_collection_name(user_id: str, doc_id: str) -> str:
    """Build a Chroma-safe collection name from UUIDs.

    Chroma names: 3–63 chars, alphanumeric or underscore, must start/end with
    alphanumeric. UUIDs contain dashes, so we strip them and take the first
    8 hex chars of each — collision risk is negligible at the per-user scale
    (we'd need ~2^16 docs for one user before a 50/50 chance).
    """
    u = str(user_id).replace("-", "")[:8]
    d = str(doc_id).replace("-", "")[:8]
    return f"u{u}_d{d}"


# --- Public API --------------------------------------------------------------

def index_document(
    user_id: str, doc_id: str, chunks: list[IndexChunk]
) -> None:
    """Embed `chunks` and persist them in a per-doc Chroma collection.

    Replaces any existing collection for this (user, doc) — re-indexing the
    same document is idempotent.
    """
    if not chunks:
        raise ValueError("index_document called with no chunks")

    name = get_collection_name(user_id, doc_id)
    # Drop any prior collection so re-indexing is a clean overwrite.
    try:
        _client.delete_collection(name)
    except Exception:
        # `delete_collection` raises if it doesn't exist; either way, we
        # proceed to create.
        pass
    collection = _client.create_collection(name)

    model = _get_model()
    texts = [c["text"] for c in chunks]
    # `encode` returns a numpy array; chroma wants list-of-lists.
    embeddings = model.encode(
        texts,
        batch_size=32,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=False,  # we use 1-distance, not raw cosine
    ).tolist()

    ids = [f"chunk_{c['chunk_index']}" for c in chunks]
    metadatas = [
        {"page": c["page"], "chunk_index": c["chunk_index"]} for c in chunks
    ]
    collection.add(
        documents=texts,
        embeddings=embeddings,
        ids=ids,
        metadatas=metadatas,
    )


def retrieve(
    user_id: str,
    doc_id: str,
    question: str,
    *,
    n_results: int = 5,
) -> list[RetrievedSource]:
    """Top-k similar chunks for `question`, scoped to one (user, doc).

    Score is `1 - cosine_distance` rounded to 3 decimals — higher is more
    relevant. Note that for unrelated chunks the underlying cosine distance
    can exceed 1.0, so scores in the bottom of the result list may be
    negative. The *relative* ordering is what matters; clients should
    treat the score as a ranking signal, not an absolute confidence.
    """
    name = get_collection_name(user_id, doc_id)
    collection = _client.get_collection(name)

    model = _get_model()
    query_emb = model.encode(
        [question], convert_to_numpy=True, show_progress_bar=False
    ).tolist()

    # Don't ask for more results than the collection has.
    k = min(n_results, max(1, collection.count()))
    results = collection.query(
        query_embeddings=query_emb,
        n_results=k,
        include=["documents", "metadatas", "distances"],
    )

    docs = results["documents"][0]
    metas = results["metadatas"][0]
    dists = results["distances"][0]
    return [
        RetrievedSource(
            text=docs[i],
            page=int(metas[i]["page"]),
            score=round(1 - float(dists[i]), 3),
        )
        for i in range(len(docs))
    ]


def delete_document(user_id: str, doc_id: str) -> None:
    """Remove the (user, doc) collection. No-op if it doesn't exist."""
    name = get_collection_name(user_id, doc_id)
    try:
        _client.delete_collection(name)
    except Exception:
        # Already gone — fine. We don't want a DELETE /documents/{id} to 500
        # just because the vector store was already cleaned up.
        pass
