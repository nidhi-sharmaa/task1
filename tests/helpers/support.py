"""Shared helpers for integration tests."""

from __future__ import annotations

import math
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chunk import Chunk, ChunkVector
from app.models.document import Document, DocumentVersion
from app.models.enums import VectorStatus, VersionStatus
from app.models.retrieval import AnswerCitation, EvidenceItem


def keyword_embedding(text: str, dim: int | None = None) -> list[float]:
    """Deterministic, keyword-separated vectors for semantic search in tests."""
    dim = dim or settings.embedding_dim
    vector = [0.01] * dim
    lower = text.lower()
    signals = {
        0: ("alpha", "renewable", "contract a"),
        1: ("beta", "maritime", "contract b"),
        2: ("gamma", "updated policy", "revision two"),
        3: ("deleted", "cleanup marker"),
    }
    for idx, keywords in signals.items():
        if any(k in lower for k in keywords):
            vector[idx] = 1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


def mock_ollama_embed(texts: list[str], model: str | None = None) -> list[list[float]]:
    return [keyword_embedding(text) for text in texts]


def mock_ollama_generate(prompt: str, model: str | None = None, **options: object) -> str:
    return "Integration test answer grounded in retrieved context."


def mock_convert(data: bytes, filename: str, mime_type: str | None = None):
    from app.services.parsing.converter import ConversionResult

    return ConversionResult(
        markdown=data.decode("utf-8"),
        method="test-stub",
        attempts=["test-stub"],
    )


def entity_counts(db: Session, *, contract_id: uuid.UUID | None = None) -> dict[str, int]:
    """Return table counts, optionally scoped to a contract."""
    def _count(model, extra=None):
        stmt = select(func.count()).select_from(model)
        if contract_id is not None and hasattr(model, "contract_id"):
            stmt = stmt.where(model.contract_id == contract_id)
        if extra is not None:
            stmt = stmt.where(extra)
        return db.scalar(stmt) or 0

    return {
        "documents": _count(Document),
        "versions": _count(DocumentVersion),
        "chunks": _count(Chunk),
        "active_chunks": _count(Chunk, Chunk.is_stale.is_(False)),
        "stale_chunks": _count(Chunk, Chunk.is_stale.is_(True)),
        "vectors": _count(ChunkVector),
        "indexed_vectors": _count(ChunkVector, ChunkVector.status == VectorStatus.INDEXED),
        "stale_vectors": _count(ChunkVector, ChunkVector.status == VectorStatus.STALE),
        "evidence": _count(EvidenceItem),
        "stale_evidence": _count(EvidenceItem, EvidenceItem.is_stale.is_(True)),
    }


def chunk_contract_map(db: Session, chunk_ids: list[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    rows = db.execute(
        select(Chunk.id, Chunk.contract_id).where(Chunk.id.in_(chunk_ids))
    ).all()
    return {row[0]: row[1] for row in rows}


def assert_no_cross_contract(
    db: Session,
    *,
    expected_contract_id: uuid.UUID,
    forbidden_contract_id: uuid.UUID,
    chunk_ids: list[uuid.UUID],
    evidence_ids: list[uuid.UUID],
    citation_ids: list[uuid.UUID] | None = None,
) -> None:
    """Fail fast on any cross-contract retrieval leakage."""
    for chunk_id in chunk_ids:
        chunk = db.get(Chunk, chunk_id)
        assert chunk is not None, f"missing chunk {chunk_id}"
        assert chunk.contract_id == expected_contract_id, (
            f"chunk {chunk_id} belongs to contract {chunk.contract_id}, "
            f"expected {expected_contract_id}"
        )
        assert chunk.contract_id != forbidden_contract_id, (
            f"CROSS-CONTRACT LEAK: chunk {chunk_id} belongs to forbidden contract"
        )

    for evidence_id in evidence_ids:
        item = db.get(EvidenceItem, evidence_id)
        assert item is not None, f"missing evidence {evidence_id}"
        assert item.contract_id == expected_contract_id, (
            f"evidence {evidence_id} belongs to contract {item.contract_id}"
        )
        assert item.contract_id != forbidden_contract_id, (
            f"CROSS-CONTRACT LEAK: evidence {evidence_id} belongs to forbidden contract"
        )

    if citation_ids:
        for citation_id in citation_ids:
            citation = db.get(AnswerCitation, citation_id)
            assert citation is not None
            assert citation.contract_id == expected_contract_id
            assert citation.contract_id != forbidden_contract_id
