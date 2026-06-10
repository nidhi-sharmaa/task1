"""Integration test: test_fts_partial_failure"""

from __future__ import annotations

import uuid

import pytest

from app.services.indexing.service import IndexingError, index_version
from app.services.validation.gates import gate_fts_integrity
from app.workers.tasks.embedding import embed_document
from app.workers.tasks.parsing import parse_document

pytestmark = pytest.mark.integration

DOC = "# FTS Partial\n\nFTS integrity gate FTS-PARTIAL-001."


def test_fts_partial_failure(create_contract, client, db, monkeypatch):
    contract = create_contract(name="FTS Partial Contract")
    response = client.post(
        "/api/v1/ingestion/upload",
        headers={"X-Contract-Id": str(contract.id)},
        files={"file": ("fts.md", DOC.encode(), "text/plain")},
        data={"external_id": "fts-partial"},
    )
    assert response.status_code == 202
    version_id = uuid.UUID(response.json()["version_id"])

    parse_document(str(version_id))
    embed_document(str(version_id))

    def fail_fts(db_session, vid):
        from app.services.validation.gates import GateResult

        return GateResult(passed=False, errors=["simulated FTS failure"])

    monkeypatch.setattr(
        "app.services.indexing.service.gate_fts_integrity",
        fail_fts,
    )

    with pytest.raises(IndexingError):
        index_version(db, version_id)

    monkeypatch.undo()
    result = gate_fts_integrity(db, version_id)
    assert result.passed
