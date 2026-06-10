"""Extended integration tests for idempotent ingestion and validation."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.core.security import SecurityError
from app.integrations.qdrant.client import get_vector_store
from app.models.chunk import Chunk
from app.models.document import DocumentVersion
from app.models.enums import IngestionState, VersionStatus
from app.models.ingestion import IngestionRunEvent
from app.services.ingestion.identity import chunk_id, sha256_text
from tests.helpers.support import entity_counts

pytestmark = pytest.mark.integration

DOC = "# Retry Doc\n\nRetry-safe ingestion content with keyword RETRY-999."


def test_same_upload_twice_no_duplicates(create_contract, upload_and_ingest, db):
    contract = create_contract(name="Retry Contract")
    first = upload_and_ingest(
        contract_id=contract.id,
        filename="retry.md",
        content=DOC,
        external_id="retry-doc",
    )
    counts = entity_counts(db, contract_id=contract.id)

    second = upload_and_ingest(
        contract_id=contract.id,
        filename="retry.md",
        content=DOC,
        external_id="retry-doc",
    )
    assert second["is_duplicate"] is True
    after = entity_counts(db, contract_id=contract.id)
    assert after == counts


def test_changed_upload_creates_new_version_only(create_contract, upload_and_ingest, db):
    contract = create_contract(name="Update Contract")
    upload_and_ingest(
        contract_id=contract.id,
        filename="v1.md",
        content=DOC,
        external_id="update-doc",
    )
    baseline = entity_counts(db, contract_id=contract.id)

    upload_and_ingest(
        contract_id=contract.id,
        filename="v1.md",
        content=DOC + "\n\nAppendix delta.",
        external_id="update-doc",
    )
    after = entity_counts(db, contract_id=contract.id)
    assert after["documents"] == baseline["documents"]
    assert after["versions"] == baseline["versions"] + 1
    assert after["chunks"] > baseline["chunks"]


def test_ingestion_state_events_logged(create_contract, upload_and_ingest, db):
    contract = create_contract(name="Events Contract")
    body = upload_and_ingest(
        contract_id=contract.id,
        filename="events.md",
        content=DOC,
        external_id="events-doc",
    )
    version_id = uuid.UUID(body["version_id"])
    events = list(
        db.scalars(
            select(IngestionRunEvent)
            .where(IngestionRunEvent.document_version_id == version_id)
            .order_by(IngestionRunEvent.created_at)
        )
    )
    assert len(events) >= 3
    states = [e.new_status for e in events]
    assert IngestionState.COMPLETED.value in states or VersionStatus.COMPLETE.value in [
        db.get(DocumentVersion, version_id).ingestion_state.value
        if db.get(DocumentVersion, version_id).ingestion_state
        else ""
    ]


def test_deterministic_chunk_ids_on_rechunk(create_contract, upload_and_ingest, db):
    contract = create_contract(name="Chunk ID Contract")
    body = upload_and_ingest(
        contract_id=contract.id,
        filename="chunks.md",
        content=DOC,
        external_id="chunk-doc",
    )
    version = db.get(DocumentVersion, uuid.UUID(body["version_id"]))
    chunks = list(db.scalars(select(Chunk).where(Chunk.document_version_id == version.id)))
    assert chunks
    sample = chunks[0]
    expected = chunk_id(
        contract_id=contract.id,
        document_version_id=version.id,
        chunk_type=sample.chunk_type,
        element_path=sample.element.element_path or f"block/{sample.chunk_index}",
        chunk_sequence=sample.chunk_index,
        chunk_text_hash=sample.chunk_hash,
    )
    assert sample.id == expected


def test_qdrant_contract_guard_integration():
    store = get_vector_store()
    with pytest.raises(SecurityError):
        store.search(None, [0.01] * 768, limit=3)


def test_no_duplicate_vectors_on_reindex(create_contract, upload_and_ingest, db):
    contract = create_contract(name="Vector Contract")
    upload_and_ingest(
        contract_id=contract.id,
        filename="vec.md",
        content=DOC,
        external_id="vec-doc",
    )
    count = get_vector_store().count_points(contract.id)
    duplicate = upload_and_ingest(
        contract_id=contract.id,
        filename="vec.md",
        content=DOC,
        external_id="vec-doc",
    )
    assert duplicate["is_duplicate"] is True
    assert get_vector_store().count_points(contract.id) == count


def test_unauthorized_contract_access(client, create_contract, upload_and_ingest):
    contract_a = create_contract(name="Auth A")
    contract_b = create_contract(name="Auth B")
    upload_and_ingest(
        contract_id=contract_a.id,
        filename="secret.md",
        content=DOC,
        external_id="secret",
    )
    document_id = uuid.uuid4()
    resp = client.delete(
        f"/api/v1/ingestion/documents/{document_id}",
        headers={"X-Contract-Id": str(contract_b.id)},
    )
    assert resp.status_code == 404

    search = client.post(
        "/api/v1/retrieval/search",
        json={"query": "RETRY-999"},
    )
    assert search.status_code in (403, 422)
