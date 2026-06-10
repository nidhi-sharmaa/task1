"""Unit test: test_qdrant_contract_guard"""

import uuid

import pytest

from app.core.security import SecurityError
from app.integrations.qdrant.client import VectorStore, deterministic_point_id
from app.services.ingestion.identity import chunk_id, sha256_text

CONTRACT = uuid.UUID("11111111-1111-4111-8111-111111111111")
VERSION = uuid.UUID("22222222-2222-4222-8222-222222222222")


def test_qdrant_contract_guard():
    store = VectorStore.__new__(VectorStore)
    with pytest.raises(SecurityError):
        store.search(None, [0.1, 0.2], limit=5)

    cid = chunk_id(
        contract_id=CONTRACT,
        document_version_id=VERSION,
        chunk_type="text",
        element_path="p/0",
        chunk_sequence=0,
        chunk_text_hash=sha256_text("x"),
    )
    assert deterministic_point_id(CONTRACT, cid) == str(cid)
