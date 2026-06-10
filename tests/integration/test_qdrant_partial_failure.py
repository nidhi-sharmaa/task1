"""Integration test: test_qdrant_partial_failure"""

from __future__ import annotations

import uuid

import pytest

from app.integrations.qdrant.client import VectorStore
from app.models.enums import VersionStatus
from app.services.indexing.service import IndexingError, index_version
from app.services.ingestion.service import finalize
from app.workers.tasks.embedding import embed_document
from app.workers.tasks.parsing import parse_document

pytestmark = pytest.mark.integration

DOC = "# Qdrant Partial\n\nPartial failure rollback QDRANT-PARTIAL-001."


def test_qdrant_partial_failure(create_contract, client, db, monkeypatch):
    contract = create_contract(name="Qdrant Partial Contract")
    response = client.post(
        "/api/v1/ingestion/upload",
        headers={"X-Contract-Id": str(contract.id)},
        files={"file": ("partial.md", DOC.encode(), "text/plain")},
        data={"external_id": "qdrant-partial"},
    )
    assert response.status_code == 202
    version_id = uuid.UUID(response.json()["version_id"])

    parse_document(str(version_id))
    embed_document(str(version_id))

    original_upsert = VectorStore.upsert
    attempts = {"n": 0}

    def flaky_upsert(self, contract_id, points):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("simulated partial Qdrant failure")
        return original_upsert(self, contract_id, points)

    monkeypatch.setattr(VectorStore, "upsert", flaky_upsert)

    with pytest.raises(IndexingError):
        index_version(db, version_id)

    db.expire_all()
    from app.models.document import DocumentVersion

    version = db.get(DocumentVersion, version_id)
    assert version.status in (VersionStatus.INDEXING, VersionStatus.FAILED)

    index_version(db, version_id)
    finalize(db, version_id=version_id)

    version = db.get(DocumentVersion, version_id)
    assert version.status == VersionStatus.COMPLETE
