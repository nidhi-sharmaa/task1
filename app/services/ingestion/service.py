"""Ingestion service: idempotent intake, versioning, and finalize/supersede."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.types import uuid7
from app.integrations.object_storage.client import get_object_storage, original_key
from app.models.chunk import Chunk, ChunkVector
from app.models.document import Document, DocumentVersion
from app.models.enums import IngestionState, SourceType, VectorStatus, VersionStatus
from app.models.source import Source
from app.services.audit.service import record_event
from app.services.ingestion.canonical_uri import normalize_canonical_uri
from app.services.ingestion.hashing import sha256_bytes
from app.services.ingestion.state_machine import transition
from app.services.retrieval.freshness import StaleReason, mark_evidence_stale_for_version


@dataclass
class IntakeResult:
    document_id: uuid.UUID
    version_id: uuid.UUID
    content_hash: str
    is_new_version: bool
    is_duplicate: bool
    needs_processing: bool


@dataclass
class FinalizeResult:
    contract_id: uuid.UUID
    version_id: uuid.UUID
    superseded_version_id: uuid.UUID | None = None
    stale_point_ids: list[str] = field(default_factory=list)


def get_or_create_upload_source(db: Session, contract_id: uuid.UUID) -> Source:
    canonical = normalize_canonical_uri("uploads", source_type="upload")
    stmt = select(Source).where(
        Source.contract_id == contract_id,
        Source.type == SourceType.UPLOAD,
        Source.canonical_uri == canonical,
    )
    source = db.scalars(stmt).first()
    if source is None:
        source = Source(
            contract_id=contract_id,
            type=SourceType.UPLOAD,
            name="uploads",
            canonical_uri=canonical,
            config={},
        )
        db.add(source)
        db.flush()
    return source


def _get_or_create_document(
    db: Session,
    *,
    contract_id: uuid.UUID,
    source_id: uuid.UUID,
    source_item_id: str,
    title: str | None,
    mime_type: str | None,
) -> Document:
    canonical = normalize_canonical_uri(source_item_id, source_type="upload")
    stmt = select(Document).where(
        Document.contract_id == contract_id,
        Document.source_id == source_id,
        Document.source_item_id == source_item_id,
    )
    document = db.scalars(stmt).first()
    if document is None:
        document = Document(
            contract_id=contract_id,
            source_id=source_id,
            source_item_id=source_item_id,
            canonical_uri=canonical,
            title=title,
            mime_type=mime_type,
        )
        db.add(document)
        db.flush()
    elif document.canonical_uri is None:
        document.canonical_uri = canonical
    return document


def intake(
    db: Session,
    *,
    contract_id: uuid.UUID,
    source_id: uuid.UUID,
    source_item_id: str,
    filename: str,
    data: bytes,
    mime_type: str | None = None,
    sync_run_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
) -> IntakeResult:
    content_hash = sha256_bytes(data)

    document = _get_or_create_document(
        db,
        contract_id=contract_id,
        source_id=source_id,
        source_item_id=source_item_id,
        title=filename,
        mime_type=mime_type,
    )
    if sync_run_id is not None:
        document.sync_run_id = sync_run_id

    existing = db.scalars(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document.id,
            DocumentVersion.content_hash == content_hash,
        )
    ).first()

    if existing is not None:
        is_complete = existing.status == VersionStatus.COMPLETE
        if is_complete:
            try:
                if existing.ingestion_state != IngestionState.COMPLETED_NO_CHANGE:
                    if existing.ingestion_state == IngestionState.HASHING:
                        transition(
                            db,
                            contract_id=contract_id,
                            document_version_id=existing.id,
                            current=existing.ingestion_state,
                            target=IngestionState.EXISTING_VERSION_DETECTED,
                            sync_run_id=sync_run_id,
                        )
                    transition(
                        db,
                        contract_id=contract_id,
                        document_version_id=existing.id,
                        current=existing.ingestion_state,
                        target=IngestionState.COMPLETED_NO_CHANGE,
                        sync_run_id=sync_run_id,
                    )
                    existing.ingestion_state = IngestionState.COMPLETED_NO_CHANGE
            except Exception:
                existing.ingestion_state = IngestionState.COMPLETED_NO_CHANGE
        db.commit()
        return IntakeResult(
            document_id=document.id,
            version_id=existing.id,
            content_hash=content_hash,
            is_new_version=False,
            is_duplicate=is_complete,
            needs_processing=not is_complete,
        )

    next_no = (
        db.scalar(
            select(func.coalesce(func.max(DocumentVersion.version_no), 0)).where(
                DocumentVersion.document_id == document.id
            )
        )
        or 0
    ) + 1

    version_id = uuid7()
    extension = "." + filename.rsplit(".", 1)[-1] if "." in filename else ""
    storage_key = original_key(contract_id, document.id, version_id, content_hash, extension)

    get_object_storage().put_bytes(
        storage_key, data, content_type=mime_type or "application/octet-stream"
    )

    version = DocumentVersion(
        id=version_id,
        contract_id=contract_id,
        document_id=document.id,
        version_identifier=content_hash,
        version_no=next_no,
        content_hash=content_hash,
        status=VersionStatus.PENDING,
        storage_key=storage_key,
        byte_size=len(data),
        mime_type=mime_type,
        ingestion_state=IngestionState.QUEUED,
        meta={"filename": filename},
    )
    db.add(version)
    db.flush()

    transition(
        db,
        contract_id=contract_id,
        document_version_id=version.id,
        current=IngestionState.QUEUED,
        target=IngestionState.STORED_ORIGINAL,
        sync_run_id=sync_run_id,
    )
    transition(
        db,
        contract_id=contract_id,
        document_version_id=version.id,
        current=IngestionState.STORED_ORIGINAL,
        target=IngestionState.HASHING,
        sync_run_id=sync_run_id,
        meta={"content_hash": content_hash},
    )

    record_event(
        db,
        contract_id=contract_id,
        action="version.created",
        entity_type="document_version",
        entity_id=version.id,
        actor_id=actor_id,
        meta={"document_id": str(document.id), "version_no": next_no, "content_hash": content_hash},
    )
    db.commit()

    return IntakeResult(
        document_id=document.id,
        version_id=version.id,
        content_hash=content_hash,
        is_new_version=True,
        is_duplicate=False,
        needs_processing=True,
    )


def set_status(
    db: Session, version_id: uuid.UUID, status: VersionStatus, error: str | None = None
) -> None:
    db.execute(
        update(DocumentVersion)
        .where(DocumentVersion.id == version_id)
        .values(status=status, error=error)
    )
    db.commit()


def finalize(db: Session, *, version_id: uuid.UUID) -> FinalizeResult:
    """Run validation gates, then promote version to current and supersede prior."""
    from app.services.validation.gates import ValidationGateError, run_validation_gates

    version = db.get(DocumentVersion, version_id)
    if version is None:
        raise ValueError(f"version {version_id} not found")

    document = db.get(Document, version.document_id)
    previous_id = document.current_version_id

    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.VALIDATION_RUNNING,
    )
    db.commit()

    gate_result = run_validation_gates(db, version_id)
    if not gate_result.passed:
        version = db.get(DocumentVersion, version_id)
        version.status = VersionStatus.FAILED
        version.error = "; ".join(gate_result.errors[:5])
        version.ingestion_state = transition(
            db,
            contract_id=version.contract_id,
            document_version_id=version.id,
            current=version.ingestion_state,
            target=IngestionState.QUARANTINED,
            message="validation gates failed",
            meta={"gate_errors": gate_result.errors},
        )
        db.commit()
        raise ValidationGateError(gate_result.errors)

    document = db.get(Document, version.document_id)
    version = db.get(DocumentVersion, version_id)
    document.current_version_id = version.id
    version.status = VersionStatus.COMPLETE
    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.COMPLETED,
    )

    result = FinalizeResult(contract_id=version.contract_id, version_id=version.id)

    if previous_id and previous_id != version.id:
        previous = db.get(DocumentVersion, previous_id)
        if previous is not None:
            previous.status = VersionStatus.SUPERSEDED
            previous.superseded_by_id = version.id
            previous.superseded_at = datetime.now(timezone.utc)

            stale_points = db.execute(
                select(ChunkVector.point_id)
                .join(Chunk, Chunk.id == ChunkVector.chunk_id)
                .where(Chunk.document_version_id == previous_id)
            ).scalars().all()
            result.stale_point_ids = [str(p) for p in stale_points]
            result.superseded_version_id = previous_id

            db.execute(
                update(Chunk)
                .where(Chunk.document_version_id == previous_id)
                .values(is_stale=True)
            )
            db.execute(
                update(ChunkVector)
                .where(
                    ChunkVector.chunk_id.in_(
                        select(Chunk.id).where(Chunk.document_version_id == previous_id)
                    )
                )
                .values(status=VectorStatus.STALE)
            )
            mark_evidence_stale_for_version(
                db, document_version_id=previous_id, reason=StaleReason.SUPERSEDED
            )
            record_event(
                db,
                contract_id=version.contract_id,
                action="version.superseded",
                entity_type="document_version",
                entity_id=previous_id,
                meta={"superseded_by": str(version.id)},
            )

    record_event(
        db,
        contract_id=version.contract_id,
        action="version.completed",
        entity_type="document_version",
        entity_id=version.id,
        meta={"document_id": str(document.id)},
    )
    db.commit()
    return result
