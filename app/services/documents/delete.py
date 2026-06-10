"""Soft-delete a document and purge its vectors from active retrieval.

Postgres rows are retained for audit; chunks and evidence are flagged stale and
vectors are removed from Qdrant (PG rows remain with status STALE).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.chunk import Chunk, ChunkVector
from app.models.document import Document, DocumentVersion
from app.models.enums import VectorStatus
from app.services.audit.service import record_event
from app.services.retrieval.freshness import StaleReason, mark_evidence_stale_for_document


@dataclass
class DeleteDocumentResult:
    document_id: uuid.UUID
    contract_id: uuid.UUID
    stale_point_ids: list[str] = field(default_factory=list)


class DocumentNotFoundError(Exception):
    pass


def delete_document(db: Session, *, contract_id: uuid.UUID, document_id: uuid.UUID) -> DeleteDocumentResult:
    document = db.get(Document, document_id)
    if document is None or document.contract_id != contract_id:
        raise DocumentNotFoundError(f"document {document_id} not found in contract {contract_id}")

    if document.deleted_at is not None:
        return DeleteDocumentResult(document_id=document.id, contract_id=contract_id)

    document.deleted_at = datetime.now(timezone.utc)

    version_ids = list(
        db.scalars(
            select(DocumentVersion.id).where(DocumentVersion.document_id == document_id)
        )
    )

    if version_ids:
        db.execute(
            update(Chunk)
            .where(Chunk.document_version_id.in_(version_ids))
            .values(is_stale=True)
        )
        stale_points = db.execute(
            select(ChunkVector.point_id)
            .join(Chunk, Chunk.id == ChunkVector.chunk_id)
            .where(Chunk.document_version_id.in_(version_ids))
        ).scalars().all()
        db.execute(
            update(ChunkVector)
            .where(
                ChunkVector.chunk_id.in_(
                    select(Chunk.id).where(Chunk.document_version_id.in_(version_ids))
                )
            )
            .values(status=VectorStatus.STALE)
        )
    else:
        stale_points = []

    mark_evidence_stale_for_document(db, document_id=document_id, reason=StaleReason.DELETED)

    record_event(
        db,
        contract_id=contract_id,
        action="document.deleted",
        entity_type="document",
        entity_id=document_id,
        meta={"version_count": len(version_ids)},
    )
    db.commit()

    return DeleteDocumentResult(
        document_id=document.id,
        contract_id=contract_id,
        stale_point_ids=[str(p) for p in stale_points],
    )
