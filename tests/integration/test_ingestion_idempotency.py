"""End-to-end ingestion idempotency and supersession tests."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.integrations.qdrant.client import get_vector_store
from app.models.chunk import Chunk, ChunkVector
from app.models.document import Document, DocumentVersion
from app.models.enums import VectorStatus, VersionStatus
from app.models.retrieval import EvidenceItem
from tests.helpers.support import entity_counts

pytestmark = pytest.mark.integration

DOC_V1 = (
    "# Energy Policy v1\n\n"
    "Contract A renewable energy baseline policy. Secret keyword ALPHA-111."
)
DOC_V1_DUPLICATE = DOC_V1
DOC_V2 = (
    "# Energy Policy v2\n\n"
    "Contract A updated policy revision two with GAMMA changes to procurement rules. "
    "Secret keyword ALPHA-111 remains for traceability."
)


def test_ingestion_idempotency(
    create_contract,
    upload_and_ingest,
    client,
    db,
):
    contract = create_contract(name="Contract A")

    first = upload_and_ingest(
        contract_id=contract.id,
        filename="energy-policy.md",
        content=DOC_V1,
        external_id="energy-policy",
    )
    document_id = uuid.UUID(first["document_id"])

    baseline = entity_counts(db, contract_id=contract.id)
    assert baseline["documents"] == 1
    assert baseline["versions"] == 1
    assert baseline["chunks"] >= 1
    assert baseline["indexed_vectors"] >= 1

    qdrant_before = get_vector_store().count_points(contract.id)

    # Identical re-upload must be a no-op across all layers.
    duplicate = upload_and_ingest(
        contract_id=contract.id,
        filename="energy-policy.md",
        content=DOC_V1_DUPLICATE,
        external_id="energy-policy",
    )
    assert duplicate["is_duplicate"] is True

    after_duplicate = entity_counts(db, contract_id=contract.id)
    assert after_duplicate["documents"] == baseline["documents"]
    assert after_duplicate["versions"] == baseline["versions"]
    assert after_duplicate["chunks"] == baseline["chunks"]
    assert after_duplicate["indexed_vectors"] == baseline["indexed_vectors"]
    assert get_vector_store().count_points(contract.id) == qdrant_before

    # Create evidence against v1 before uploading modified content.
    answer_v1 = client.post(
        "/api/v1/retrieval/answer",
        headers={"X-Contract-Id": str(contract.id)},
        json={"query": "renewable energy ALPHA-111"},
    )
    assert answer_v1.status_code == 200
    v1_evidence_ids = answer_v1.json()["evidence_ids"]
    assert v1_evidence_ids

    # Modified upload -> new version, supersede chain, stale artifacts.
    second = upload_and_ingest(
        contract_id=contract.id,
        filename="energy-policy.md",
        content=DOC_V2,
        external_id="energy-policy",
    )
    assert second["is_new_version"] is True
    assert second["is_duplicate"] is False

    after_modified = entity_counts(db, contract_id=contract.id)
    assert after_modified["documents"] == baseline["documents"]
    assert after_modified["versions"] == baseline["versions"] + 1

    versions = list(
        db.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_no)
        )
    )
    assert len(versions) == 2
    old_version, new_version = versions
    assert old_version.status == VersionStatus.SUPERSEDED
    assert old_version.superseded_by_id == new_version.id
    assert new_version.status == VersionStatus.COMPLETE

    document = db.get(Document, document_id)
    assert document.current_version_id == new_version.id

    old_chunks = db.scalars(
        select(Chunk).where(Chunk.document_version_id == old_version.id)
    ).all()
    assert old_chunks
    assert all(c.is_stale for c in old_chunks)

    new_chunks = db.scalars(
        select(Chunk).where(Chunk.document_version_id == new_version.id)
    ).all()
    assert new_chunks
    assert all(not c.is_stale for c in new_chunks)

    old_vectors = db.scalars(
        select(ChunkVector)
        .join(Chunk, Chunk.id == ChunkVector.chunk_id)
        .where(Chunk.document_version_id == old_version.id)
    ).all()
    assert old_vectors
    assert all(v.status == VectorStatus.STALE for v in old_vectors)

    # Superseded evidence from v1 must be flagged stale.
    for evidence_id in v1_evidence_ids:
        item = db.get(EvidenceItem, uuid.UUID(str(evidence_id)))
        assert item is not None
        assert item.is_stale is True

    # Retrieval must only surface the latest version's chunks.
    search = client.post(
        "/api/v1/retrieval/search",
        headers={"X-Contract-Id": str(contract.id)},
        json={"query": "updated policy GAMMA procurement"},
    )
    assert search.status_code == 200
    results = search.json()["results"]
    assert results, "expected hits from the latest version"
    returned_version_ids = {uuid.UUID(r["document_version_id"]) for r in results}
    assert old_version.id not in returned_version_ids
    assert all(vid == new_version.id for vid in returned_version_ids)

    returned_chunk_ids = {uuid.UUID(r["chunk_id"]) for r in results}
    new_chunk_ids = {c.id for c in new_chunks}
    assert returned_chunk_ids.issubset(new_chunk_ids)
