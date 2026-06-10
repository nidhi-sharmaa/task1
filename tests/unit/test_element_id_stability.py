"""Unit test: test_element_id_stability"""

import uuid

from app.services.ingestion.identity import element_id, sha256_text

CONTRACT = uuid.UUID("11111111-1111-4111-8111-111111111111")
VERSION = uuid.UUID("22222222-2222-4222-8222-222222222222")


def test_element_id_stability():
    kwargs = dict(
        contract_id=CONTRACT,
        document_version_id=VERSION,
        element_path="root/paragraph/0",
        sequence_index=0,
        text_hash=sha256_text("stable element text"),
    )
    first = element_id(**kwargs)
    second = element_id(**kwargs)
    assert first == second
    changed = {**kwargs, "text_hash": sha256_text("other")}
    assert element_id(**changed) != first
