"""Ingestion state machine with validated transitions and sync_run_events logging."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.enums import IngestionState
from app.models.ingestion import SyncRunEvent
from app.services.audit.service import record_event


_TRANSITIONS: dict[IngestionState, frozenset[IngestionState]] = {
    IngestionState.QUEUED: frozenset(
        {
            IngestionState.FETCHING,
            IngestionState.STORED_ORIGINAL,
            IngestionState.HASHING,
            IngestionState.PARSING_MARKITDOWN,
            IngestionState.CANCELLED,
        }
    ),
    IngestionState.FETCHING: frozenset(
        {IngestionState.STORED_ORIGINAL, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.STORED_ORIGINAL: frozenset(
        {IngestionState.HASHING, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.HASHING: frozenset(
        {
            IngestionState.EXISTING_VERSION_DETECTED,
            IngestionState.PARSING_MARKITDOWN,
            IngestionState.FAILED,
            IngestionState.CANCELLED,
        }
    ),
    IngestionState.EXISTING_VERSION_DETECTED: frozenset(
        {IngestionState.COMPLETED_NO_CHANGE, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.PARSING_MARKITDOWN: frozenset(
        {
            IngestionState.PARSING_UNSTRUCTURED,
            IngestionState.OCR_REQUIRED,
            IngestionState.NORMALIZED,
            IngestionState.FAILED,
            IngestionState.QUARANTINED,
            IngestionState.CANCELLED,
        }
    ),
    IngestionState.PARSING_UNSTRUCTURED: frozenset(
        {
            IngestionState.OCR_REQUIRED,
            IngestionState.NORMALIZED,
            IngestionState.FAILED,
            IngestionState.QUARANTINED,
            IngestionState.CANCELLED,
        }
    ),
    IngestionState.OCR_REQUIRED: frozenset(
        {IngestionState.OCR_RUNNING, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.OCR_RUNNING: frozenset(
        {IngestionState.NORMALIZED, IngestionState.FAILED, IngestionState.QUARANTINED, IngestionState.CANCELLED}
    ),
    IngestionState.NORMALIZED: frozenset(
        {IngestionState.ELEMENTS_EXTRACTED, IngestionState.FAILED, IngestionState.QUARANTINED, IngestionState.CANCELLED}
    ),
    IngestionState.ELEMENTS_EXTRACTED: frozenset(
        {IngestionState.CHUNKING, IngestionState.FAILED, IngestionState.QUARANTINED, IngestionState.CANCELLED}
    ),
    IngestionState.CHUNKING: frozenset(
        {IngestionState.CHUNKED, IngestionState.FAILED, IngestionState.QUARANTINED, IngestionState.CANCELLED}
    ),
    IngestionState.CHUNKED: frozenset(
        {IngestionState.EMBEDDING, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.EMBEDDING: frozenset(
        {IngestionState.EMBEDDED, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.EMBEDDED: frozenset(
        {
            IngestionState.FTS_INDEXING,
            IngestionState.VECTOR_INDEXING,
            IngestionState.INDEXED,
            IngestionState.FAILED,
            IngestionState.CANCELLED,
        }
    ),
    IngestionState.FTS_INDEXING: frozenset(
        {IngestionState.VECTOR_INDEXING, IngestionState.INDEXED, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.VECTOR_INDEXING: frozenset(
        {IngestionState.INDEXED, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.INDEXED: frozenset(
        {IngestionState.VALIDATION_RUNNING, IngestionState.COMPLETED, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.VALIDATION_RUNNING: frozenset(
        {IngestionState.COMPLETED, IngestionState.QUARANTINED, IngestionState.FAILED, IngestionState.CANCELLED}
    ),
    IngestionState.COMPLETED: frozenset({IngestionState.COMPLETED_NO_CHANGE}),
    IngestionState.COMPLETED_NO_CHANGE: frozenset(),
    IngestionState.QUARANTINED: frozenset(
        {IngestionState.FAILED, IngestionState.QUEUED, IngestionState.PARSING_MARKITDOWN}
    ),
    IngestionState.FAILED: frozenset(
        {
            IngestionState.QUEUED,
            IngestionState.PARSING_MARKITDOWN,
            IngestionState.EMBEDDED,
            IngestionState.FTS_INDEXING,
            IngestionState.VECTOR_INDEXING,
        }
    ),
    IngestionState.CANCELLED: frozenset(),
}


class InvalidStateTransition(Exception):
    """Raised when an ingestion state transition is not allowed."""


def validate_transition(current: IngestionState | None, target: IngestionState) -> None:
    if current is None:
        return
    allowed = _TRANSITIONS.get(current, frozenset())
    if target not in allowed and current != target:
        raise InvalidStateTransition(f"cannot transition from {current.value} to {target.value}")


def transition(
    db: Session,
    *,
    contract_id: uuid.UUID,
    document_version_id: uuid.UUID,
    current: IngestionState | None,
    target: IngestionState,
    sync_run_id: uuid.UUID | None = None,
    message: str | None = None,
    meta: dict[str, Any] | None = None,
) -> IngestionState:
    """Validate and record a state transition in sync_run_events."""
    validate_transition(current, target)
    event = SyncRunEvent(
        contract_id=contract_id,
        document_version_id=document_version_id,
        sync_run_id=sync_run_id,
        previous_status=current.value if current else None,
        new_status=target.value,
        message=message,
        metadata_json=meta or {},
    )
    db.add(event)
    record_event(
        db,
        contract_id=contract_id,
        action="ingestion.state_transition",
        entity_type="document_version",
        entity_id=document_version_id,
        meta={"from": current.value if current else None, "to": target.value, **(meta or {})},
    )
    db.flush()
    return target
