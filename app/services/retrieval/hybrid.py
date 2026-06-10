"""Merge + rerank + context assembly for hybrid retrieval.

Merge uses Reciprocal Rank Fusion (RRF), which combines ranked lists robustly
without needing comparable raw score scales:

    rrf(chunk) = Σ_source  weight_source / (k + rank_source)

Results are then hydrated with provenance (document, version, page, section,
classification, ingestion source, freshness) — all contract-filtered — and the
top results are assembled into a citation-numbered context block.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chunk import Chunk
from app.models.document import Document, DocumentElement, DocumentVersion
from app.models.enums import ElementType
from app.models.source import Source
from app.services.retrieval.types import Candidate, RankedChunk


def reciprocal_rank_fusion(
    fts: list[Candidate], vector: list[Candidate]
) -> dict[uuid.UUID, Candidate]:
    """Union candidates by chunk_id, accumulating per-source rank/score."""
    merged: dict[uuid.UUID, Candidate] = {}
    for c in fts:
        merged.setdefault(c.chunk_id, Candidate(chunk_id=c.chunk_id))
        merged[c.chunk_id].fts_score = c.fts_score
        merged[c.chunk_id].fts_rank = c.fts_rank
    for c in vector:
        merged.setdefault(c.chunk_id, Candidate(chunk_id=c.chunk_id))
        merged[c.chunk_id].vector_score = c.vector_score
        merged[c.chunk_id].vector_rank = c.vector_rank
    return merged


def _rrf_score(cand: Candidate) -> float:
    k = settings.rrf_k
    score = 0.0
    if cand.fts_rank is not None:
        score += settings.fts_weight / (k + cand.fts_rank)
    if cand.vector_rank is not None:
        score += settings.vector_weight / (k + cand.vector_rank)
    return score


def _method(cand: Candidate) -> str:
    if cand.fts_rank is not None and cand.vector_rank is not None:
        return "hybrid"
    if cand.vector_rank is not None:
        return "vector"
    return "fts"


def _section_for(db: Session, element: DocumentElement | None) -> str | None:
    if element is None:
        return None
    if element.element_type == ElementType.HEADING:
        return element.text
    if element.parent_element_id:
        parent = db.get(DocumentElement, element.parent_element_id)
        if parent and parent.element_type == ElementType.HEADING:
            return parent.text
    return None


def merge_and_rerank(
    db: Session, *, contract_id: uuid.UUID, fts: list[Candidate], vector: list[Candidate]
) -> list[RankedChunk]:
    merged = reciprocal_rank_fusion(fts, vector)
    if not merged:
        return []

    # Re-fetch chunks under the contract filter — this drops any candidate that
    # does not belong to the contract (defense in depth on the vector hits).
    chunk_ids = list(merged.keys())
    chunks = {
        c.id: c
        for c in db.scalars(
            select(Chunk)
            .join(DocumentVersion, Chunk.document_version_id == DocumentVersion.id)
            .join(Document, DocumentVersion.document_id == Document.id)
            .where(
                Chunk.id.in_(chunk_ids),
                Chunk.contract_id == contract_id,
                Chunk.is_stale.is_(False),
                Document.deleted_at.is_(None),
            )
        )
    }

    scored = sorted(
        (cand for cid, cand in merged.items() if cid in chunks),
        key=_rrf_score,
        reverse=True,
    )
    if not scored:
        return []

    top_score = _rrf_score(scored[0]) or 1.0
    ranked: list[RankedChunk] = []
    for rank, cand in enumerate(scored):
        chunk = chunks[cand.chunk_id]
        version = db.get(DocumentVersion, chunk.document_version_id)
        document = db.get(Document, version.document_id) if version else None
        source = db.get(Source, document.source_id) if document else None
        element = db.get(DocumentElement, chunk.element_id) if chunk.element_id else None

        final = _rrf_score(cand)
        ranked.append(
            RankedChunk(
                chunk_id=chunk.id,
                document_id=document.id if document else None,
                document_version_id=version.id if version else None,
                text=chunk.text,
                score=final,
                fts_score=cand.fts_score,
                vector_score=cand.vector_score,
                rank=rank,
                retrieval_method=_method(cand),
                page=element.page if element else None,
                section=_section_for(db, element),
                classification=document.classification if document else None,
                ingestion_source=source.type.value if source else None,
                freshness_at=version.created_at if version else None,
                snippet=chunk.text[:300],
            )
        )

    # Confidence = relative strength vs the top hit, clamped to [0, 1].
    for rc in ranked:
        rc.confidence = min(1.0, rc.score / top_score) if top_score else 0.0
    return ranked


def build_context(ranked: list[RankedChunk], max_chars: int | None = None) -> str:
    """Assemble a citation-numbered context block ([1], [2], ...)."""
    max_chars = max_chars or settings.context_max_chars
    parts: list[str] = []
    total = 0
    for i, rc in enumerate(ranked, start=1):
        header = f"[{i}] (doc={rc.document_id} section={rc.section or '-'} page={rc.page or '-'})"
        block = f"{header}\n{rc.text}"
        if total + len(block) > max_chars:
            break
        parts.append(block)
        total += len(block)
    return "\n\n".join(parts)
