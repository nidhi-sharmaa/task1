"""Unit test: test_deterministic_hashing"""

from app.services.ingestion.identity import sha256_bytes, sha256_text


def test_deterministic_hashing():
    data = b"contract-scoped content"
    assert sha256_bytes(data) == sha256_bytes(data)
    assert len(sha256_bytes(data)) == 64
    assert sha256_text("alpha") == sha256_text("alpha")
    assert sha256_text("alpha") != sha256_text("beta")
