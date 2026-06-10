"""Unit test: test_chunk_id_stability"""

import uuid

from app.services.ingestion.identity import chunk_id, sha256_text

CONTRACT = uuid.UUID("11111111-1111-4111-8111-111111111111")
VERSION = uuid.UUID("22222222-2222-4222-8222-222222222222")


def test_chunk_id_stability():
    kwargs = dict(
        contract_id=CONTRACT,
        document_version_id=VERSION,
        chunk_type="text",
        element_path="root/paragraph/0",
        chunk_sequence=0,
        chunk_text_hash=sha256_text("stable chunk"),
    )
    assert chunk_id(**kwargs) == chunk_id(**kwargs)
    other = {**kwargs, "chunk_sequence": 1}
    assert chunk_id(**other) != chunk_id(**kwargs)
