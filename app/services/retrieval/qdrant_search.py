"""Qdrant semantic search service (contract-enforced).

The query is embedded with Ollama and searched against the contract's Qdrant
collection. Contract isolation is enforced two ways:
  * collection_per_contract — the collection itself is contract-specific;
  * shared_with_payload_filter — a mandatory contract_id payload filter
    (applied inside VectorStore.search).
Either way a cross-contract hit is impossible.
"""

from __future__ import annotations

import uuid

from app.core.config import settings
from app.integrations.ollama.client import get_ollama
from app.integrations.qdrant.client import get_vector_store
from app.services.retrieval.types import Candidate


def embed_query(query: str) -> list[float]:
    vectors = get_ollama().embed([query])
    return vectors[0] if vectors else []


def vector_search(
    *, contract_id: uuid.UUID, query: str, limit: int, score_threshold: float | None = None
) -> tuple[list[Candidate], dict]:
    """Return (candidates, trace). Candidates carry the vector score + rank."""
    vector = embed_query(query)
    if not vector:
        return [], {"vector_hits": 0, "reason": "empty_embedding"}

    store = get_vector_store()
    points = store.search(
        contract_id=contract_id,
        vector=vector,
        limit=limit,
        score_threshold=score_threshold if score_threshold is not None else settings.retrieval_min_score,
    )

    candidates: list[Candidate] = []
    for position, point in enumerate(points):
        payload = point.payload or {}
        chunk_id_raw = payload.get("chunk_id")
        if not chunk_id_raw:
            continue
        # Defense in depth: never trust a point whose payload escapes the tenant.
        if str(payload.get("contract_id")) not in (str(contract_id), "None", ""):
            continue
        candidates.append(
            Candidate(
                chunk_id=uuid.UUID(chunk_id_raw),
                vector_score=float(point.score),
                vector_rank=position,
            )
        )
    trace = {"vector_hits": len(candidates), "embedding_dim": len(vector)}
    return candidates, trace
