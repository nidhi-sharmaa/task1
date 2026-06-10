"""End-to-end acceptance test for contract-scoped evidence platform guarantees."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.integrations.qdrant.client import get_vector_store
from app.models.chunk import Chunk, ChunkVector
from app.models.document import DocumentVersion
from app.models.enums import VectorStatus
from app.models.retrieval import EvidenceItem
from tests.helpers.support import entity_counts

pytestmark = pytest.mark.integration

DOC_V1 = "# E2E Policy\n\nBaseline E2E content with marker E2E-ALPHA."
DOC_V2 = "# E2E Policy v2\n\nUpdated E2E content with marker E2E-BETA."


def test_e2e_evidence_platform_acceptance(
    create_contract,
    upload_and_ingest,
    client,
    db,
):
    contract_a = create_contract(name="E2E Contract A")
    contract_b = create_contract(name="E2E Contract B")

    # Ingest baseline in both contracts (cross-contract isolation setup).
    upload_and_ingest(
        contract_id=contract_a.id,
        filename="e2e-a.md",
        content=DOC_V1,
        external_id="e2e-a",
    )
    upload_and_ingest(
        contract_id=contract_b.id,
        filename="e2e-b.md",
        content="# Other\n\nContract B only E2E-GAMMA.",
        external_id="e2e-b",
    )

    baseline = entity_counts(db, contract_id=contract_a.id)
    qdrant_baseline = get_vector_store().count_points(contract_a.id)

    # No duplicate ingestion.
    dup = upload_and_ingest(
        contract_id=contract_a.id,
        filename="e2e-a.md",
        content=DOC_V1,
        external_id="e2e-a",
    )
    assert dup["is_duplicate"] is True
    assert entity_counts(db, contract_id=contract_a.id) == baseline
    assert get_vector_store().count_points(contract_a.id) == qdrant_baseline

    # Create answer with evidence before update.
    answer_v1 = client.post(
        "/api/v1/retrieval/answer",
        headers={"X-Contract-Id": str(contract_a.id)},
        json={"query": "E2E-ALPHA baseline"},
    )
    assert answer_v1.status_code == 200
    v1_body = answer_v1.json()
    assert v1_body["is_grounded"] is True
    assert v1_body["evidence_ids"]
    v1_evidence_ids = [uuid.UUID(e) for e in v1_body["evidence_ids"]]

    # Safe update handling — new version, no duplicate documents.
    updated = upload_and_ingest(
        contract_id=contract_a.id,
        filename="e2e-a.md",
        content=DOC_V2,
        external_id="e2e-a",
    )
    assert updated["is_new_version"] is True
    after_update = entity_counts(db, contract_id=contract_a.id)
    assert after_update["documents"] == baseline["documents"]
    assert after_update["versions"] == baseline["versions"] + 1

    # Stale evidence from v1 must not appear in new answers.
    for eid in v1_evidence_ids:
        assert db.get(EvidenceItem, eid).is_stale is True

    answer_v2 = client.post(
        "/api/v1/retrieval/answer",
        headers={"X-Contract-Id": str(contract_a.id)},
        json={"query": "E2E-BETA updated"},
    )
    assert answer_v2.status_code == 200
    v2_body = answer_v2.json()
    assert v2_body["is_grounded"] is True
    v2_chunk_ids = {
        uuid.UUID(e["chunk_id"])
        for e in client.get(
            f"/api/v1/retrieval/answers/{v2_body['answer_id']}",
            headers={"X-Contract-Id": str(contract_a.id)},
        ).json()["evidence"]
        if e.get("chunk_id")
    }
    v1_chunk_ids = {
        db.get(EvidenceItem, eid).chunk_id for eid in v1_evidence_ids if db.get(EvidenceItem, eid)
    }
    assert not (v2_chunk_ids & v1_chunk_ids)

    # No cross-contract retrieval.
    search_b = client.post(
        "/api/v1/retrieval/search",
        headers={"X-Contract-Id": str(contract_b.id)},
        json={"query": "E2E-ALPHA baseline"},
    )
    assert search_b.status_code == 200
    for hit in search_b.json()["results"]:
        chunk = db.get(Chunk, uuid.UUID(hit["chunk_id"]))
        assert chunk.contract_id == contract_b.id

    # Safe delete handling.
    document_id = uuid.UUID(updated["document_id"])
    delete_resp = client.delete(
        f"/api/v1/ingestion/documents/{document_id}",
        headers={"X-Contract-Id": str(contract_a.id)},
    )
    assert delete_resp.status_code == 200
    assert get_vector_store().count_points(contract_a.id) == 0

    stale_vectors = db.scalar(
        select(func.count())
        .select_from(ChunkVector)
        .where(
            ChunkVector.contract_id == contract_a.id,
            ChunkVector.status == VectorStatus.STALE,
        )
    )
    assert stale_vectors >= 1

    post_delete_search = client.post(
        "/api/v1/retrieval/search",
        headers={"X-Contract-Id": str(contract_a.id)},
        json={"query": "E2E-BETA"},
    )
    assert post_delete_search.json()["results"] == []

    # No answer without evidence (after delete, retrieval is empty).
    empty = client.post(
        "/api/v1/retrieval/answer",
        headers={"X-Contract-Id": str(contract_a.id)},
        json={"query": "E2E-BETA"},
    )
    assert empty.status_code == 200
    empty_body = empty.json()
    assert empty_body["is_grounded"] is False
    assert empty_body["evidence_ids"] == []
    assert empty_body["trace"].get("insufficient_evidence") is True
    assert empty_body.get("answer_type") == "insufficient_evidence"

    # No duplicate chunks or vectors in DB for contract A.
    chunk_rows = db.scalar(
        select(func.count()).select_from(Chunk).where(Chunk.contract_id == contract_a.id)
    )
    vector_rows = db.scalar(
        select(func.count()).select_from(ChunkVector).where(ChunkVector.contract_id == contract_a.id)
    )
    assert chunk_rows == vector_rows

    versions = list(
        db.scalars(
            select(DocumentVersion).where(DocumentVersion.contract_id == contract_a.id)
        )
    )
    assert len(versions) >= 2
