"""Parsing orchestration with validation gates, artifacts, and state transitions."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.integrations.object_storage.client import get_object_storage, markdown_key, normalized_key
from app.models.document import DocumentVersion
from app.models.enums import IngestionState, VersionStatus
from app.services.ingestion.chunking_policy import CHUNKING_POLICY_VERSION
from app.services.ingestion.identity import sha256_bytes, sha256_text
from app.services.ingestion.state_machine import transition
from app.services.parsing import chunker, converter, elements, normalizer
from app.services.parsing.validation import validate_parser_output
from app.services.storage.artifacts import ArtifactStorage

logger = get_logger(__name__)

PARSER_NAME = "snap-parser"
PARSER_VERSION = "1.0.0"


@dataclass
class ParseResult:
    version_id: uuid.UUID
    method: str
    element_count: int
    chunk_count: int
    quarantined: bool = False


def _build_parser_report(
    *,
    conv,
    normalized: dict,
    element_rows: list,
    chunk_manifest: list[dict],
    artifact_hashes: dict[str, str],
    validation_errors: list[dict] | None = None,
) -> dict:
    blocks = normalized.get("blocks", [])
    char_count = sum(len(b.get("text", "") or "") for b in blocks)
    word_count = sum(len((b.get("text", "") or "").split()) for b in blocks)
    return {
        "parser_name": PARSER_NAME,
        "parser_version": PARSER_VERSION,
        "fallback_used": conv.method != "markitdown",
        "ocr_used": conv.method == "ocr",
        "page_count": normalized.get("page_count", 1),
        "character_count": char_count,
        "word_count": word_count,
        "table_count": sum(1 for b in blocks if b.get("type") == "table"),
        "image_count": sum(1 for b in blocks if b.get("type") in ("figure", "image")),
        "element_count": len(element_rows),
        "chunk_count": len(chunk_manifest),
        "detected_language": normalized.get("language", "unknown"),
        "parse_confidence": normalized.get("confidence", 1.0),
        "chunking_policy_version": CHUNKING_POLICY_VERSION,
        "warnings": conv.attempts if hasattr(conv, "attempts") else [],
        "errors": validation_errors or [],
        "artifact_hashes": artifact_hashes,
    }


def parse_version(db: Session, version_id: uuid.UUID) -> ParseResult:
    version = db.get(DocumentVersion, version_id)
    if version is None:
        raise ValueError(f"version {version_id} not found")

    current_state = version.ingestion_state or IngestionState.HASHING
    version.status = VersionStatus.PARSING
    if current_state != IngestionState.PARSING_MARKITDOWN:
        version.ingestion_state = transition(
            db,
            contract_id=version.contract_id,
            document_version_id=version.id,
            current=current_state,
            target=IngestionState.PARSING_MARKITDOWN,
            meta={"stage": "parse_start"},
        )
    db.commit()

    storage = get_object_storage()
    data = storage.get_bytes(version.storage_key)
    filename = (version.meta or {}).get("filename", version.storage_key.rsplit("/", 1)[-1])

    conv = converter.convert(data, filename=filename, mime_type=version.mime_type)
    normalized = normalizer.to_normalized(conv.markdown, conv.method)

    md_key = markdown_key(version.contract_id, version.document_id, version.id)
    nj_key = normalized_key(version.contract_id, version.document_id, version.id)
    storage.put_bytes(md_key, conv.markdown.encode("utf-8"), content_type="text/markdown")
    storage.put_bytes(nj_key, json.dumps(normalized).encode("utf-8"), content_type="application/json")
    version.markdown_storage_key = md_key
    version.normalized_storage_key = nj_key
    version.meta = {**(version.meta or {}), "conversion_method": conv.method}
    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.NORMALIZED,
    )
    db.commit()

    artifacts = ArtifactStorage(
        contract_id=version.contract_id,
        document_id=version.document_id,
        version_id=version.id,
    )
    artifacts.put_bytes("original_file", data)
    artifacts.put_json("original_metadata.json", {"filename": filename, "mime_type": version.mime_type})
    artifacts.put_bytes("converted_markdown.md", conv.markdown.encode("utf-8"), "text/markdown")
    artifacts.put_json("normalized.json", normalized)
    artifacts.put_bytes("converted_markdown.md", conv.markdown.encode("utf-8"), "text/markdown")

    element_rows = elements.persist_elements(db, version, normalized)
    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.ELEMENTS_EXTRACTED,
    )
    db.commit()

    artifacts.put_json(
        "document_elements.json",
        [
            {
                "id": str(e.id),
                "element_type": e.element_type.value,
                "element_path": e.element_path,
                "order_index": e.order_index,
                "text": e.text,
            }
            for e in element_rows
        ],
    )

    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.CHUNKING,
    )
    db.commit()

    chunk_count, chunk_manifest = chunker.persist_chunks(db, version, element_rows)
    artifacts.put_json("chunk_manifest.json", {"chunks": chunk_manifest, "policy_version": CHUNKING_POLICY_VERSION})

    artifact_hashes = {
        "original": sha256_bytes(data),
        "markdown": sha256_text(conv.markdown),
        "normalized": sha256_text(json.dumps(normalized, sort_keys=True)),
    }

    validation = validate_parser_output(
        markdown=conv.markdown,
        normalized=normalized,
        elements=element_rows,
        chunks=chunk_manifest,
        contract_id=version.contract_id,
        document_version_id=version.id,
    )

    report = _build_parser_report(
        conv=conv,
        normalized=normalized,
        element_rows=element_rows,
        chunk_manifest=chunk_manifest,
        artifact_hashes=artifact_hashes,
        validation_errors=validation.to_report_errors() if not validation.passed else None,
    )
    artifacts.put_json("parser_report.json", report)

    if not validation.passed:
        version.status = VersionStatus.FAILED
        version.error = "; ".join(e.message for e in validation.errors)
        version.ingestion_state = transition(
            db,
            contract_id=version.contract_id,
            document_version_id=version.id,
            current=version.ingestion_state,
            target=IngestionState.QUARANTINED,
            meta={"errors": validation.to_report_errors()},
        )
        db.commit()
        logger.warning("parse quarantined version=%s errors=%s", version_id, validation.errors)
        return ParseResult(
            version_id=version_id,
            method=conv.method,
            element_count=len(element_rows),
            chunk_count=chunk_count,
            quarantined=True,
        )

    version.status = VersionStatus.CHUNKED
    version.ingestion_state = transition(
        db,
        contract_id=version.contract_id,
        document_version_id=version.id,
        current=version.ingestion_state,
        target=IngestionState.CHUNKED,
    )
    db.commit()

    logger.info(
        "parsed version=%s method=%s elements=%d chunks=%d",
        version_id, conv.method, len(element_rows), chunk_count,
    )
    return ParseResult(
        version_id=version_id,
        method=conv.method,
        element_count=len(element_rows),
        chunk_count=chunk_count,
    )
