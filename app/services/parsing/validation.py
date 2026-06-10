"""Parser output validation and quarantine gates."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings


@dataclass
class ParserValidationError:
    code: str
    message: str


@dataclass
class ParserValidationResult:
    passed: bool
    errors: list[ParserValidationError] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_report_errors(self) -> list[dict[str, str]]:
        return [{"code": e.code, "message": e.message} for e in self.errors]


def validate_parser_output(
    *,
    markdown: str | None,
    normalized: dict[str, Any] | None,
    elements: list[Any],
    chunks: list[dict[str, Any]],
    contract_id: uuid.UUID,
    document_version_id: uuid.UUID,
) -> ParserValidationResult:
    """Validate parsed artifacts before indexing."""
    result = ParserValidationResult(passed=True)
    seen_chunk_ids: set[str] = set()

    if not markdown or not markdown.strip():
        result.errors.append(ParserValidationError("missing_markdown", "markdown exists and is non-empty"))
    if not normalized or not isinstance(normalized.get("blocks"), list):
        result.errors.append(
            ParserValidationError("missing_normalized", "normalized json with blocks exists")
        )
    if not elements:
        result.errors.append(ParserValidationError("missing_elements", "document elements exist"))
    if not chunks:
        result.errors.append(ParserValidationError("missing_chunks", "chunk manifest exists"))

    element_ids = {getattr(e, "id", None) for e in elements}

    for idx, chunk in enumerate(chunks):
        cid = str(chunk.get("id", ""))
        if not cid:
            result.errors.append(ParserValidationError("chunk_missing_id", f"chunk {idx} missing id"))
            continue
        if cid in seen_chunk_ids:
            result.errors.append(ParserValidationError("duplicate_chunk_id", f"duplicate chunk id {cid}"))
        seen_chunk_ids.add(cid)

        text = (chunk.get("text") or "").strip()
        if not text:
            result.errors.append(ParserValidationError("empty_chunk", f"chunk {cid} is empty"))
        if len(text) > settings.context_max_chars:
            result.errors.append(
                ParserValidationError("oversized_chunk", f"chunk {cid} exceeds max size")
            )
        if chunk.get("contract_id") != str(contract_id):
            result.errors.append(
                ParserValidationError("chunk_missing_contract", f"chunk {cid} missing contract_id")
            )
        if chunk.get("document_version_id") != str(document_version_id):
            result.errors.append(
                ParserValidationError(
                    "chunk_missing_version", f"chunk {cid} missing document_version_id"
                )
            )
        eid = chunk.get("element_id")
        if eid and uuid.UUID(str(eid)) not in element_ids:
            result.errors.append(
                ParserValidationError("chunk_orphan_element", f"chunk {cid} maps to unknown element")
            )

    result.passed = not result.errors
    return result
