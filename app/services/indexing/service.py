"""Indexing service: FTS verify, upsert vectors into Qdrant with rollback on failure."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.integrations.qdrant.client import get_vector_store
from app.integrations.redis.client import clear_staged_embeddings, peek_embeddings
from app.models.chunk import ChunkVector
from app.models.document import DocumentVersion
from app.models.enums import IngestionState, VectorStatus, VersionStatus
from app.services.ingestion.state_machine import transition
from app.services.validation.gates import (
    ValidationGateError,
    gate_fts_integrity,
    gate_vector_integrity,
)

logger = get_logger(__name__)


class IndexingError(Exception):
    """Raised when vector or FTS indexing fails."""


@dataclass
class IndexResult:
    version_id: uuid.UUID
    indexed: int


def _run_fts_indexing(db: Session, version: DocumentVersion) -> None:
    """Gate 4 checkpoint: verify generated FTS rows before vector indexing."""
    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.FTS_INDEXING,
    )
    db.commit()
    fts_gate = gate_fts_integrity(db, version.id)
    if not fts_gate.passed:
        version.ingestion_state = transition(
            db,
            contract_id=version.contract_id,
            document_version_id=version.id,
            current=version.ingestion_state,
            target=IngestionState.FAILED,
            message="FTS integrity gate failed",
            meta={"errors": fts_gate.errors},
        )
        db.commit()
        raise IndexingError(f"FTS indexing failed: {fts_gate.errors}")


def index_version(db: Session, version_id: uuid.UUID) -> IndexResult:
    version = db.get(DocumentVersion, version_id)
    if version is None:
        raise ValueError(f"version {version_id} not found")

    _run_fts_indexing(db, version)
    version = db.get(DocumentVersion, version_id)

    version.status = VersionStatus.INDEXING
    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.VECTOR_INDEXING,
    )
    db.commit()

    store = get_vector_store()
    store.ensure_collection(version.contract_id, settings.embedding_dim)

    staged = peek_embeddings(version_id)
    point_ids: list[str] = []
    if staged:
        points = [(item["point_id"], item["vector"], item["payload"]) for item in staged]
        point_ids = [p[0] for p in points]
        chunk_ids = [uuid.UUID(item["chunk_id"]) for item in staged]
        try:
            store.upsert(version.contract_id, points)
        except Exception as exc:
            logger.error("partial Qdrant upsert failed, rolling back points=%d", len(point_ids))
            try:
                store.delete_points(version.contract_id, point_ids)
            except Exception as rollback_exc:  # noqa: BLE001
                logger.error("Qdrant rollback failed: %s", rollback_exc)
            db.execute(
                update(ChunkVector)
                .where(ChunkVector.chunk_id.in_(chunk_ids))
                .values(status=VectorStatus.FAILED, error=str(exc))
            )
            version.ingestion_state = transition(
                db,
                contract_id=version.contract_id,
                document_version_id=version.id,
                current=version.ingestion_state,
                target=IngestionState.FAILED,
                message="Qdrant upsert failed",
                meta={"point_ids": point_ids},
            )
            db.commit()
            raise IndexingError(f"Qdrant indexing failed: {exc}") from exc

        clear_staged_embeddings(version_id)
        db.execute(
            update(ChunkVector)
            .where(ChunkVector.chunk_id.in_(chunk_ids))
            .values(status=VectorStatus.INDEXED, indexed_at=datetime.now(timezone.utc), error=None)
        )
        db.commit()

    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.INDEXED,
    )
    vector_gate = gate_vector_integrity(db, version_id)
    if not vector_gate.passed:
        if point_ids:
            store.delete_points(version.contract_id, point_ids)
        version.ingestion_state = transition(
            db,
            contract_id=version.contract_id,
            document_version_id=version.id,
            current=version.ingestion_state,
            target=IngestionState.FAILED,
            message="vector integrity gate failed post-index",
            meta={"errors": vector_gate.errors},
        )
        db.commit()
        raise ValidationGateError(vector_gate.errors)

    db.commit()
    logger.info("indexed version=%s points=%d", version_id, len(staged))
    return IndexResult(version_id=version_id, indexed=len(staged))


def purge_points(contract_id: uuid.UUID, point_ids: list[str]) -> None:
    if not point_ids:
        return
    get_vector_store().delete_points(contract_id, point_ids)
