"""Deterministic identity utilities for contract-scoped ingestion.

Element IDs, chunk IDs, and evidence IDs are derived from stable inputs so
reprocessing the same content yields identical identities.
"""

from __future__ import annotations

import hashlib
import uuid

_NAMESPACE_ELEMENT = uuid.UUID("6b1f0c2e-0001-4000-8000-000000000001")
_NAMESPACE_CHUNK = uuid.UUID("6b1f0c2e-0002-4000-8000-000000000001")
_NAMESPACE_EVIDENCE = uuid.UUID("6b1f0c2e-0003-4000-8000-000000000001")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def deterministic_uuid(namespace: uuid.UUID, *parts: str) -> uuid.UUID:
    """UUID5 over joined parts (deterministic given the same inputs)."""
    payload = "|".join(parts)
    return uuid.uuid5(namespace, payload)


def element_id(
    *,
    contract_id: uuid.UUID,
    document_version_id: uuid.UUID,
    element_path: str,
    sequence_index: int,
    text_hash: str,
) -> uuid.UUID:
    return deterministic_uuid(
        _NAMESPACE_ELEMENT,
        str(contract_id),
        str(document_version_id),
        element_path,
        str(sequence_index),
        text_hash,
    )


def chunk_id(
    *,
    contract_id: uuid.UUID,
    document_version_id: uuid.UUID,
    chunk_type: str,
    element_path: str,
    chunk_sequence: int,
    chunk_text_hash: str,
) -> uuid.UUID:
    return deterministic_uuid(
        _NAMESPACE_CHUNK,
        str(contract_id),
        str(document_version_id),
        chunk_type,
        element_path,
        str(chunk_sequence),
        chunk_text_hash,
    )


def evidence_id(
    *,
    contract_id: uuid.UUID,
    answer_id: uuid.UUID,
    source_chunk_id: uuid.UUID,
    locator_json: str,
    quoted_text_hash: str,
) -> uuid.UUID:
    return deterministic_uuid(
        _NAMESPACE_EVIDENCE,
        str(contract_id),
        str(answer_id),
        str(source_chunk_id),
        locator_json,
        quoted_text_hash,
    )
