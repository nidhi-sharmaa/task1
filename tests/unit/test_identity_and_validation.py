"""Unit tests for deterministic identity and validation utilities."""

from __future__ import annotations

import uuid

import pytest

from app.core.security import SecurityError
from app.integrations.qdrant.client import VectorStore, deterministic_point_id
from app.services.ingestion.canonical_uri import normalize_canonical_uri
from app.services.ingestion.identity import (
    chunk_id,
    element_id,
    evidence_id,
    sha256_bytes,
    sha256_text,
)
from app.services.parsing.validation import validate_parser_output


CONTRACT = uuid.UUID("11111111-1111-4111-8111-111111111111")
VERSION = uuid.UUID("22222222-2222-4222-8222-222222222222")
ANSWER = uuid.UUID("33333333-3333-4333-8333-333333333333")
CHUNK = uuid.UUID("44444444-4444-4444-8444-444444444444")


class TestDeterministicHashing:
    def test_sha256_bytes_stable(self):
        data = b"hello world"
        assert sha256_bytes(data) == sha256_bytes(data)
        assert len(sha256_bytes(data)) == 64

    def test_sha256_text_stable(self):
        assert sha256_text("alpha") == sha256_text("alpha")
        assert sha256_text("alpha") != sha256_text("beta")


class TestDeterministicElementIds:
    def test_element_id_deterministic(self):
        kwargs = dict(
            contract_id=CONTRACT,
            document_version_id=VERSION,
            element_path="root/paragraph/0",
            sequence_index=0,
            text_hash=sha256_text("sample"),
        )
        assert element_id(**kwargs) == element_id(**kwargs)

    def test_element_id_changes_with_content(self):
        base = dict(
            contract_id=CONTRACT,
            document_version_id=VERSION,
            element_path="root/paragraph/0",
            sequence_index=0,
        )
        assert element_id(**base, text_hash=sha256_text("a")) != element_id(
            **base, text_hash=sha256_text("b")
        )


class TestDeterministicChunkIds:
    def test_chunk_id_deterministic(self):
        kwargs = dict(
            contract_id=CONTRACT,
            document_version_id=VERSION,
            chunk_type="text",
            element_path="root/paragraph/0",
            chunk_sequence=0,
            chunk_text_hash=sha256_text("chunk text"),
        )
        assert chunk_id(**kwargs) == chunk_id(**kwargs)

    def test_chunk_id_unique_per_sequence(self):
        base = dict(
            contract_id=CONTRACT,
            document_version_id=VERSION,
            chunk_type="text",
            element_path="root/paragraph/0",
            chunk_text_hash=sha256_text("chunk text"),
        )
        assert chunk_id(**base, chunk_sequence=0) != chunk_id(**base, chunk_sequence=1)


class TestCanonicalUri:
    def test_upload_uri_normalized(self):
        assert normalize_canonical_uri("Energy-Policy.md", source_type="upload") == (
            "upload://energy-policy.md"
        )

    def test_url_strips_tracking_params(self):
        uri = normalize_canonical_uri(
            "https://Example.com/docs/page?utm_source=x&id=42", source_type="web"
        )
        assert uri == "https://example.com/docs/page?id=42"

    def test_whitespace_and_slashes(self):
        assert normalize_canonical_uri("  foo//bar/  ", source_type="upload") == "upload://foo/bar"


class TestParserValidation:
    def test_validation_passes_valid_manifest(self):
        class El:
            id = uuid.uuid4()

        el = El()
        chunks = [
            {
                "id": str(uuid.uuid4()),
                "contract_id": str(CONTRACT),
                "document_version_id": str(VERSION),
                "element_id": str(el.id),
                "text": "non-empty chunk",
            }
        ]
        result = validate_parser_output(
            markdown="# Title\n\nBody",
            normalized={"blocks": [{"type": "paragraph", "text": "Body"}]},
            elements=[el],
            chunks=chunks,
            contract_id=CONTRACT,
            document_version_id=VERSION,
        )
        assert result.passed

    def test_validation_fails_empty_chunks(self):
        result = validate_parser_output(
            markdown="",
            normalized={"blocks": []},
            elements=[],
            chunks=[],
            contract_id=CONTRACT,
            document_version_id=VERSION,
        )
        assert not result.passed
        codes = {e.code for e in result.errors}
        assert "missing_markdown" in codes
        assert "missing_chunks" in codes


class TestQdrantContractGuard:
    def test_search_raises_without_contract_id(self):
        store = VectorStore.__new__(VectorStore)
        with pytest.raises(SecurityError):
            store.search(None, [0.1, 0.2], limit=5)

    def test_point_id_equals_chunk_id(self):
        cid = chunk_id(
            contract_id=CONTRACT,
            document_version_id=VERSION,
            chunk_type="text",
            element_path="p/0",
            chunk_sequence=0,
            chunk_text_hash=sha256_text("x"),
        )
        assert deterministic_point_id(CONTRACT, cid) == str(cid)
