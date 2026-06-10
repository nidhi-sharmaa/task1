"""Embedding service: compute vectors for a version's live chunks (Ollama)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.integrations.ollama.client import get_ollama
from app.integrations.qdrant.client import deterministic_point_id, get_vector_store
from app.integrations.redis.client import stage_embeddings
from app.models.chunk import Chunk, ChunkVector
from app.models.document import Document, DocumentVersion
from app.models.enums import IngestionState, VectorStatus, VersionStatus
from app.models.source import Source
from app.services.ingestion.state_machine import transition

logger = get_logger(__name__)


@dataclass
class EmbedResult:
    version_id: uuid.UUID
    embedded: int
    skipped_already_indexed: int


def embed_version(db: Session, version_id: uuid.UUID, batch_size: int = 32) -> EmbedResult:
    version = db.get(DocumentVersion, version_id)
    if version is None:
        raise ValueError(f"version {version_id} not found")
    version.status = VersionStatus.EMBEDDING
    from app.services.validation.gates import validate_pre_index_gate

    pre_gate = validate_pre_index_gate(db, version_id)
    if not pre_gate.passed:
        raise ValueError(f"pre-index gate failed: {pre_gate.errors}")
    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.EMBEDDING,
    )
    db.commit()

    contract_id = version.contract_id
    collection = get_vector_store().collection_name(contract_id)
    document = db.get(Document, version.document_id)
    source = db.get(Source, document.source_id) if document else None
    now = datetime.now(timezone.utc).isoformat()

    chunks = list(
        db.scalars(
            select(Chunk).where(
                Chunk.document_version_id == version_id,
                Chunk.is_stale.is_(False),
            )
        )
    )
    chunk_ids = [c.id for c in chunks]
    existing: dict[uuid.UUID, ChunkVector] = {}
    if chunk_ids:
        existing = {
            cv.chunk_id: cv
            for cv in db.scalars(
                select(ChunkVector).where(ChunkVector.chunk_id.in_(chunk_ids))
            )
        }

    to_embed: list[Chunk] = []
    skipped = 0
    for chunk in chunks:
        cv = existing.get(chunk.id)
        if cv is not None and cv.status == VectorStatus.INDEXED:
            skipped += 1
            continue
        to_embed.append(chunk)

    staged: list[dict] = []
    for start in range(0, len(to_embed), batch_size):
        batch = to_embed[start : start + batch_size]
        vectors = get_ollama().embed([c.text for c in batch])
        for chunk, vector in zip(batch, vectors):
            point_id = deterministic_point_id(contract_id, chunk.id)
            element = chunk.element
            cv = existing.get(chunk.id)
            if cv is None:
                cv = ChunkVector(
                    contract_id=contract_id,
                    chunk_id=chunk.id,
                    collection=collection,
                    point_id=uuid.UUID(point_id),
                    embedding_model=settings.ollama_embedding_model,
                    dim=len(vector),
                    status=VectorStatus.PENDING,
                )
                db.add(cv)
            else:
                cv.status = VectorStatus.PENDING
                cv.point_id = uuid.UUID(point_id)
                cv.collection = collection
                cv.dim = len(vector)
            payload = {
                "source_id": str(document.source_id) if document else None,
                "document_id": str(version.document_id),
                "document_version_id": str(version.id),
                "chunk_id": str(chunk.id),
                "element_id": str(chunk.element_id) if chunk.element_id else None,
                "chunk_type": chunk.chunk_type,
                "page_start": element.page if element else None,
                "page_end": element.page if element else None,
                "heading_path": element.element_path if element else None,
                "acl_scope": document.classification if document else "unclassified",
                "classification": document.classification if document else "unclassified",
                "ingestion_source": source.type.value if source else None,
                "created_by": None,
                "updated_at": now,
                "is_current": True,
                "is_superseded": False,
                "content_hash": version.content_hash,
                "chunk_hash": chunk.chunk_hash,
                "embedding_model": settings.ollama_embedding_model,
                "embedding_dimension": len(vector),
                "embedding_version": "1",
                "chunk_index": chunk.chunk_index,
                "text": chunk.text[:500],
            }
            staged.append(
                {
                    "chunk_id": str(chunk.id),
                    "point_id": point_id,
                    "vector": vector,
                    "payload": payload,
                }
            )
    db.commit()

    if staged:
        stage_embeddings(version_id, staged)

    if version.ingestion_state != IngestionState.EMBEDDED:
        version.ingestion_state = transition(
            db,
            contract_id=version.contract_id,
            document_version_id=version.id,
            current=version.ingestion_state,
            target=IngestionState.EMBEDDED,
        )
    db.commit()

    logger.info("embedded version=%s new=%d skipped=%d", version_id, len(staged), skipped)
    return EmbedResult(version_id=version_id, embedded=len(staged), skipped_already_indexed=skipped)
