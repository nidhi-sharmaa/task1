"""DocumentElements -> Chunks (token-packed with overlap).

Chunk IDs are deterministic: hash(contract_id + document_version_id + chunk_type +
element_path + chunk_sequence + chunk_text_hash).

Idempotency: ON CONFLICT (document_version_id, chunk_hash) DO NOTHING.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chunk import Chunk
from app.models.document import DocumentElement, DocumentVersion
from app.services.ingestion.chunking_policy import CHUNKING_POLICY_VERSION
from app.services.ingestion.identity import chunk_id as deterministic_chunk_id
from app.services.ingestion.identity import sha256_text


@dataclass
class _Span:
    element_id: uuid.UUID
    element_path: str
    text: str
    char_start: int
    char_end: int


def _build_spans(elements: list[DocumentElement]) -> list[_Span]:
    spans: list[_Span] = []
    cursor = 0
    for el in elements:
        text = (el.text or "").strip()
        if not text:
            continue
        start = cursor
        end = start + len(text)
        spans.append(
            _Span(
                element_id=el.id,
                element_path=el.element_path or f"block/{el.order_index}",
                text=text,
                char_start=start,
                char_end=end,
            )
        )
        cursor = end + 2
    return spans


def _pack(spans: list[_Span], target: int, overlap: int) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    buf: list[_Span] = []
    buf_tokens = 0
    carry = ""

    def flush() -> None:
        nonlocal buf, buf_tokens, carry
        if not buf:
            return
        core = "\n\n".join(s.text for s in buf)
        text = f"{carry}\n\n{core}".strip() if carry else core
        chunks.append(
            {
                "element_id": buf[0].element_id,
                "element_path": buf[0].element_path,
                "char_start": buf[0].char_start,
                "char_end": buf[-1].char_end,
                "text": text,
                "token_count": len(text.split()),
            }
        )
        words = core.split()
        carry = " ".join(words[-overlap:]) if overlap and words else ""
        buf = []
        buf_tokens = 0

    for span in spans:
        wc = len(span.text.split())
        if buf and buf_tokens + wc > target:
            flush()
        buf.append(span)
        buf_tokens += wc
    flush()
    return chunks


def persist_chunks(db: Session, version: DocumentVersion, elements: list[DocumentElement]) -> tuple[int, list[dict[str, Any]]]:
    spans = _build_spans(elements)
    packed = _pack(spans, settings.chunk_target_tokens, settings.chunk_overlap_tokens)
    if not packed:
        return 0, []

    version.chunking_policy_version = CHUNKING_POLICY_VERSION
    rows: list[dict[str, Any]] = []
    manifest: list[dict[str, Any]] = []

    for idx, c in enumerate(packed):
        chunk_type = "text"
        text_hash = sha256_text(c["text"])
        cid = deterministic_chunk_id(
            contract_id=version.contract_id,
            document_version_id=version.id,
            chunk_type=chunk_type,
            element_path=c["element_path"],
            chunk_sequence=idx,
            chunk_text_hash=text_hash,
        )
        row = {
            "id": cid,
            "contract_id": version.contract_id,
            "document_version_id": version.id,
            "element_id": c["element_id"],
            "chunk_index": idx,
            "chunk_type": chunk_type,
            "text": c["text"],
            "token_count": c["token_count"],
            "char_start": c["char_start"],
            "char_end": c["char_end"],
            "chunk_hash": text_hash,
            "is_stale": False,
        }
        rows.append(row)
        manifest.append(
            {
                "id": str(cid),
                "contract_id": str(version.contract_id),
                "document_version_id": str(version.id),
                "element_id": str(c["element_id"]),
                "element_path": c["element_path"],
                "chunk_sequence": idx,
                "chunk_type": chunk_type,
                "chunk_hash": text_hash,
                "text": c["text"],
            }
        )

    stmt = pg_insert(Chunk).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["document_version_id", "chunk_hash"])
    db.execute(stmt)
    db.commit()
    return len(rows), manifest
