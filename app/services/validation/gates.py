"""Eight validation gates enforced before version activation."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import SecurityError
from app.integrations.qdrant.client import get_vector_store
from app.models.chunk import Chunk, ChunkVector
from app.models.contract import Contract
from app.models.document import Document, DocumentVersion
from app.models.enums import VectorStatus, VersionStatus
from app.services.storage.artifacts import ArtifactStorage


class ValidationGateError(Exception):
    """Raised when one or more validation gates fail."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


@dataclass
class GateResult:
    passed: bool
    errors: list[str] = field(default_factory=list)


@dataclass
class ValidationGatesResult:
    passed: bool
    errors: list[str] = field(default_factory=list)
    gates: dict[str, GateResult] = field(default_factory=dict)


def gate_contract_boundary(db: Session, version_id: uuid.UUID) -> GateResult:
    """Gate 1: all entities share the same contract_id."""
    version = db.get(DocumentVersion, version_id)
    if version is None:
        return GateResult(passed=False, errors=[f"version {version_id} not found"])
    document = db.get(Document, version.document_id)
    if document is None:
        return GateResult(passed=False, errors=["document missing for version"])
    errors: list[str] = []
    if document.contract_id != version.contract_id:
        errors.append("document.contract_id != version.contract_id")
    chunks = db.scalars(
        select(Chunk).where(Chunk.document_version_id == version_id, Chunk.is_stale.is_(False))
    ).all()
    for chunk in chunks:
        if chunk.contract_id != version.contract_id:
            errors.append(f"chunk {chunk.id} contract mismatch")
        vectors = db.scalars(
            select(ChunkVector).where(ChunkVector.chunk_id == chunk.id)
        ).all()
        for cv in vectors:
            if cv.contract_id != chunk.contract_id:
                errors.append(f"vector row {cv.id} contract mismatch")
            if cv.status == VectorStatus.INDEXED and str(cv.point_id) != str(chunk.id):
                errors.append(f"vector point_id != chunk_id for chunk {chunk.id}")
    return GateResult(passed=not errors, errors=errors)


def gate_artifact_completeness(db: Session, version_id: uuid.UUID) -> GateResult:
    """Gate 2: required parsed artifacts exist in object storage."""
    version = db.get(DocumentVersion, version_id)
    if version is None:
        return GateResult(passed=False, errors=[f"version {version_id} not found"])
    storage = ArtifactStorage(
        contract_id=version.contract_id,
        document_id=version.document_id,
        version_id=version.id,
    )
    required = [
        "original_file",
        "original_metadata.json",
        "parser_report.json",
        "document_elements.json",
        "chunk_manifest.json",
    ]
    errors: list[str] = []
    for name in required:
        if not storage.exists(name):
            errors.append(f"missing artifact: {name}")
    has_markdown = storage.exists("converted_markdown.md")
    has_normalized = storage.exists("normalized.json")
    if not has_markdown and not has_normalized:
        errors.append("missing converted_markdown.md and normalized.json")
    if version.markdown_storage_key is None and version.normalized_storage_key is None:
        if not has_markdown and not has_normalized:
            errors.append("version has no markdown/normalized storage keys")
    return GateResult(passed=not errors, errors=errors)


def gate_chunk_integrity(db: Session, version_id: uuid.UUID) -> GateResult:
    """Gate 3: chunk count, uniqueness, hashes, non-empty, size limits."""
    version = db.get(DocumentVersion, version_id)
    if version is None:
        return GateResult(passed=False, errors=[f"version {version_id} not found"])
    chunks = list(
        db.scalars(
            select(Chunk).where(Chunk.document_version_id == version_id, Chunk.is_stale.is_(False))
        )
    )
    errors: list[str] = []
    if not chunks:
        errors.append("no live chunks for version")
    seen_ids: set[uuid.UUID] = set()
    for chunk in chunks:
        if chunk.id in seen_ids:
            errors.append(f"duplicate chunk id {chunk.id}")
        seen_ids.add(chunk.id)
        if not (chunk.text or "").strip():
            errors.append(f"empty chunk {chunk.id}")
        if len(chunk.text) > settings.context_max_chars:
            errors.append(f"oversized chunk {chunk.id}")
        if not chunk.chunk_hash or len(chunk.chunk_hash) != 64:
            errors.append(f"invalid chunk_hash on {chunk.id}")
        if chunk.element_id is None:
            errors.append(f"chunk {chunk.id} has no element mapping")
    return GateResult(passed=not errors, errors=errors)


def gate_fts_integrity(db: Session, version_id: uuid.UUID) -> GateResult:
    """Gate 4: every current chunk has an FTS row with matching scope."""
    version = db.get(DocumentVersion, version_id)
    if version is None:
        return GateResult(passed=False, errors=[f"version {version_id} not found"])
    rows = db.execute(
        select(Chunk.id, Chunk.contract_id, Chunk.document_version_id, Chunk.text_search)
        .where(Chunk.document_version_id == version_id, Chunk.is_stale.is_(False))
    ).all()
    errors: list[str] = []
    if not rows:
        errors.append("no chunks to verify FTS")
    for chunk_id, contract_id, doc_version_id, text_search in rows:
        if contract_id != version.contract_id:
            errors.append(f"FTS chunk {chunk_id} contract mismatch")
        if doc_version_id != version_id:
            errors.append(f"FTS chunk {chunk_id} version mismatch")
        if text_search is None:
            errors.append(f"chunk {chunk_id} missing FTS vector")
    return GateResult(passed=not errors, errors=errors)


def gate_vector_integrity(db: Session, version_id: uuid.UUID) -> GateResult:
    """Gate 5: one indexed vector per live chunk; point_id == chunk_id."""
    version = db.get(DocumentVersion, version_id)
    if version is None:
        return GateResult(passed=False, errors=[f"version {version_id} not found"])
    chunks = list(
        db.scalars(
            select(Chunk).where(Chunk.document_version_id == version_id, Chunk.is_stale.is_(False))
        )
    )
    errors: list[str] = []
    for chunk in chunks:
        vectors = list(
            db.scalars(
                select(ChunkVector).where(
                    ChunkVector.chunk_id == chunk.id,
                    ChunkVector.status == VectorStatus.INDEXED,
                )
            )
        )
        if len(vectors) != 1:
            errors.append(f"chunk {chunk.id} expected 1 indexed vector, got {len(vectors)}")
            continue
        cv = vectors[0]
        if str(cv.point_id) != str(chunk.id):
            errors.append(f"point_id != chunk_id for chunk {chunk.id}")
        if cv.contract_id != chunk.contract_id:
            errors.append(f"vector payload contract mismatch for chunk {chunk.id}")
        if cv.dim != settings.embedding_dim:
            errors.append(f"embedding dim mismatch for chunk {chunk.id}")
    return GateResult(passed=not errors, errors=errors)


def gate_version_integrity(db: Session, version_id: uuid.UUID) -> GateResult:
    """Gate 6: version eligible for promotion (not superseded/deleted)."""
    version = db.get(DocumentVersion, version_id)
    if version is None:
        return GateResult(passed=False, errors=[f"version {version_id} not found"])
    document = db.get(Document, version.document_id)
    if document is None:
        return GateResult(passed=False, errors=["document missing"])
    errors: list[str] = []
    if document.deleted_at is not None:
        errors.append("document is deleted")
    if version.status == VersionStatus.SUPERSEDED:
        errors.append("version is superseded")
    if version.status == VersionStatus.FAILED and version.ingestion_state:
        if version.ingestion_state.value == "quarantined":
            errors.append("version is quarantined")
    return GateResult(passed=not errors, errors=errors)


def gate_retrieval_isolation(db: Session, version_id: uuid.UUID) -> GateResult:
    """Gate 7: contract-scoped retrieval; unfiltered search blocked."""
    version = db.get(DocumentVersion, version_id)
    if version is None:
        return GateResult(passed=False, errors=[f"version {version_id} not found"])
    errors: list[str] = []
    store = get_vector_store()
    try:
        store.search(None, [0.0] * settings.embedding_dim, limit=1)
        errors.append("unfiltered Qdrant search was not blocked")
    except SecurityError:
        pass
    wrong_contract = uuid.uuid4()
    if store.count_points(wrong_contract) != 0:
        errors.append("unexpected points in wrong contract collection")
    sample = db.scalars(
        select(Chunk.text)
        .where(Chunk.document_version_id == version_id, Chunk.is_stale.is_(False))
        .limit(1)
    ).first()
    if sample:
        hits = db.execute(
            text(
                "SELECT COUNT(*) FROM chunks c "
                "JOIN documents d ON d.id = (SELECT document_id FROM document_versions WHERE id = :vid) "
                "WHERE c.document_version_id = :vid AND c.is_stale = false "
                "AND c.contract_id = :cid"
            ),
            {"vid": str(version_id), "cid": str(version.contract_id)},
        ).scalar()
        if hits == 0:
            errors.append("contract-scoped FTS query returned no chunks for current version")
    return GateResult(passed=not errors, errors=errors)


def gate_evidence_freshness(db: Session, version_id: uuid.UUID) -> GateResult:
    """Gate 8: live chunks are not stale; document not deleted."""
    version = db.get(DocumentVersion, version_id)
    if version is None:
        return GateResult(passed=False, errors=[f"version {version_id} not found"])
    document = db.get(Document, version.document_id)
    errors: list[str] = []
    if document and document.deleted_at is not None:
        errors.append("document deleted — chunks must not be current")
    stale_live = db.scalar(
        select(func.count())
        .select_from(Chunk)
        .where(Chunk.document_version_id == version_id, Chunk.is_stale.is_(True))
    )
    if stale_live:
        errors.append(f"version has {stale_live} stale chunks (expected 0 for new version)")
    if version.status == VersionStatus.SUPERSEDED:
        errors.append("superseded version must not pass freshness gate")
    return GateResult(passed=not errors, errors=errors)


def run_validation_gates(db: Session, version_id: uuid.UUID) -> ValidationGatesResult:
    """Run all eight gates; fail closed on any error."""
    gates = {
        "contract_boundary": gate_contract_boundary(db, version_id),
        "artifact_completeness": gate_artifact_completeness(db, version_id),
        "chunk_integrity": gate_chunk_integrity(db, version_id),
        "fts_integrity": gate_fts_integrity(db, version_id),
        "vector_integrity": gate_vector_integrity(db, version_id),
        "version_integrity": gate_version_integrity(db, version_id),
        "retrieval_isolation": gate_retrieval_isolation(db, version_id),
        "evidence_freshness": gate_evidence_freshness(db, version_id),
    }
    all_errors: list[str] = []
    for name, result in gates.items():
        if not result.passed:
            all_errors.extend(f"{name}: {e}" for e in result.errors)
    return ValidationGatesResult(
        passed=not all_errors,
        errors=all_errors,
        gates=gates,
    )


# Legacy helpers retained for pre-index checks.
def validate_contract_gate(db: Session, contract_id: uuid.UUID) -> GateResult:
    contract = db.get(Contract, contract_id)
    if contract is None:
        return GateResult(passed=False, errors=[f"contract {contract_id} not found"])
    if contract.status.value != "active":
        return GateResult(passed=False, errors=[f"contract {contract_id} is not active"])
    return GateResult(passed=True)


def validate_pre_index_gate(db: Session, version_id: uuid.UUID) -> GateResult:
    version = db.get(DocumentVersion, version_id)
    if version is None:
        return GateResult(passed=False, errors=[f"version {version_id} not found"])
    if version.ingestion_state and version.ingestion_state.value == "quarantined":
        return GateResult(passed=False, errors=["version is quarantined"])
    if version.status not in (
        VersionStatus.CHUNKED,
        VersionStatus.EMBEDDING,
        VersionStatus.INDEXING,
        VersionStatus.COMPLETE,
    ):
        return GateResult(passed=False, errors=[f"unexpected version status {version.status.value}"])
    return GateResult(passed=True)


def validate_post_index_gate(db: Session, version_id: uuid.UUID) -> GateResult:
    return gate_vector_integrity(db, version_id)
