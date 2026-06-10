"""End-to-end document delete cleanup tests."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.integrations.qdrant.client import get_vector_store
from app.models.chunk import Chunk, ChunkVector
from app.models.document import Document
from app.models.enums import VectorStatus
from app.models.retrieval import EvidenceItem

pytestmark = pytest.mark.integration

DOC = (
    "# Cleanup Policy\n\n"
    "This document contains the deleted cleanup marker for integration testing."
)


def test_document_delete_cleanup(
    create_contract,
    upload_and_ingest,
    client,
    db,
):
    contract = create_contract(name="Contract A")

    uploaded = upload_and_ingest(
        contract_id=contract.id,
        filename="cleanup-policy.md",
        content=DOC,
        external_id="cleanup-policy",
    )
    document_id = uuid.UUID(uploaded["document_id"])

    # Create ledger evidence tied to this document.
    answer_resp = client.post(
        "/api/v1/retrieval/answer",
        headers={"X-Contract-Id": str(contract.id)},
        json={"query": "deleted cleanup marker"},
    )
    assert answer_resp.status_code == 200
    evidence_ids = [uuid.UUID(e) for e in answer_resp.json()["evidence_ids"]]
    assert evidence_ids

    chunks_before = list(
        db.scalars(select(Chunk).where(Chunk.contract_id == contract.id))
    )
    assert chunks_before
    assert all(not c.is_stale for c in chunks_before)

    vectors_before = list(
        db.scalars(select(ChunkVector).where(ChunkVector.contract_id == contract.id))
    )
    assert vectors_before
    assert all(v.status == VectorStatus.INDEXED for v in vectors_before)
    assert get_vector_store().count_points(contract.id) >= len(vectors_before)

    delete_resp = client.delete(
        f"/api/v1/ingestion/documents/{document_id}",
        headers={"X-Contract-Id": str(contract.id)},
    )
    assert delete_resp.status_code == 200, delete_resp.text
    delete_body = delete_resp.json()
    assert delete_body["deleted"] is True
    assert delete_body["vectors_purged"] >= 1

    db.expire_all()
    document = db.get(Document, document_id)
    assert document is not None
    assert document.deleted_at is not None

    chunks_after = list(
        db.scalars(select(Chunk).where(Chunk.contract_id == contract.id))
    )
    assert chunks_after
    assert all(c.is_stale for c in chunks_after)

    vectors_after = list(
        db.scalars(select(ChunkVector).where(ChunkVector.contract_id == contract.id))
    )
    assert vectors_after
    assert all(v.status == VectorStatus.STALE for v in vectors_after)
    assert get_vector_store().count_points(contract.id) == 0

    for evidence_id in evidence_ids:
        item = db.get(EvidenceItem, evidence_id)
        assert item is not None
        assert item.is_stale is True

    search = client.post(
        "/api/v1/retrieval/search",
        headers={"X-Contract-Id": str(contract.id)},
        json={"query": "deleted cleanup marker"},
    )
    assert search.status_code == 200
    assert search.json()["results"] == []
    assert search.json()["context"] == ""

    answer_after = client.post(
        "/api/v1/retrieval/answer",
        headers={"X-Contract-Id": str(contract.id)},
        json={"query": "deleted cleanup marker"},
    )
    assert answer_after.status_code == 200
    assert answer_after.json()["is_grounded"] is False
    assert answer_after.json()["evidence_ids"] == []
