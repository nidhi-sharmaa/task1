"""Integration test: test_retry_recovery"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.integrations.qdrant.client import get_vector_store
from app.models.chunk import Chunk
from app.models.document import DocumentVersion
from app.models.enums import VersionStatus
from tests.helpers.support import entity_counts

pytestmark = pytest.mark.integration

DOC = "# Retry Recovery\n\nSafe retry marker RETRY-RECOVER-001."


def test_retry_recovery(create_contract, upload_and_ingest, db):
    contract = create_contract(name="Retry Recovery Contract")

    first = upload_and_ingest(
        contract_id=contract.id,
        filename="recover.md",
        content=DOC,
        external_id="recover-doc",
    )
    version_id = uuid.UUID(first["version_id"])
    baseline = entity_counts(db, contract_id=contract.id)
    qdrant_count = get_vector_store().count_points(contract.id)

    duplicate = upload_and_ingest(
        contract_id=contract.id,
        filename="recover.md",
        content=DOC,
        external_id="recover-doc",
    )
    assert duplicate["is_duplicate"] is True
    assert entity_counts(db, contract_id=contract.id) == baseline
    assert get_vector_store().count_points(contract.id) == qdrant_count

    version = db.get(DocumentVersion, version_id)
    assert version.status == VersionStatus.COMPLETE

    chunk_ids = db.scalars(
        select(Chunk.id).where(Chunk.document_version_id == version_id)
    ).all()
    assert len(chunk_ids) == len(set(chunk_ids))
