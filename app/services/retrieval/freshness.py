"""Evidence freshness tracking and stale-evidence guards."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.chunk import Chunk
from app.models.retrieval import EvidenceItem


class StaleReason(str, Enum):
    SUPERSEDED = "superseded"
    DELETED = "deleted"
    CHUNK_STALE = "chunk_stale"
    UNAUTHORIZED = "unauthorized"


def mark_evidence_stale_for_version(
    db: Session,
    *,
    document_version_id: uuid.UUID,
    reason: StaleReason,
) -> int:
    """Flag all evidence citing chunks from a superseded version."""
    now = datetime.now(timezone.utc)
    result = db.execute(
        update(EvidenceItem)
        .where(EvidenceItem.document_version_id == document_version_id)
        .values(is_stale=True, stale_reason=reason.value, freshness_at=now)
    )
    return result.rowcount or 0


def mark_evidence_stale_for_document(
    db: Session,
    *,
    document_id: uuid.UUID,
    reason: StaleReason,
) -> int:
    now = datetime.now(timezone.utc)
    result = db.execute(
        update(EvidenceItem)
        .where(EvidenceItem.document_id == document_id)
        .values(is_stale=True, stale_reason=reason.value, freshness_at=now)
    )
    return result.rowcount or 0


def filter_fresh_chunk_ids(db: Session, chunk_ids: list[uuid.UUID]) -> list[uuid.UUID]:
    """Return only chunk ids that are current (not stale, parent doc not deleted)."""
    if not chunk_ids:
        return []
    from app.models.document import Document, DocumentVersion

    rows = db.execute(
        select(Chunk.id)
        .join(DocumentVersion, DocumentVersion.id == Chunk.document_version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            Chunk.id.in_(chunk_ids),
            Chunk.is_stale.is_(False),
            Document.deleted_at.is_(None),
        )
    ).scalars().all()
    return list(rows)


def is_evidence_usable(item: EvidenceItem) -> bool:
    return not item.is_stale
