"""Normalized JSON -> DocumentElement rows (typed, ordered, hierarchical).

Element IDs are deterministic: hash(contract_id + document_version_id +
element_path + sequence_index + text_hash).

Idempotent: if elements already exist for the version they are reused.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import DocumentElement, DocumentVersion
from app.models.enums import ElementType
from app.services.ingestion.identity import element_id as deterministic_element_id
from app.services.ingestion.identity import sha256_text

_TYPE_MAP = {
    "title": ElementType.TITLE,
    "heading": ElementType.HEADING,
    "paragraph": ElementType.PARAGRAPH,
    "list": ElementType.LIST,
    "list_item": ElementType.LIST_ITEM,
    "table": ElementType.TABLE,
    "code": ElementType.CODE,
    "figure": ElementType.FIGURE,
    "image": ElementType.IMAGE,
    "caption": ElementType.CAPTION,
    "email_header": ElementType.EMAIL_HEADER,
    "email_body": ElementType.EMAIL_BODY,
    "email_attachment": ElementType.EMAIL_ATTACHMENT,
    "slide_text": ElementType.SLIDE_TEXT,
    "footnote": ElementType.FOOTNOTE,
    "metadata": ElementType.METADATA,
    "summary": ElementType.SUMMARY,
}


def _element_path(heading_stack: list[tuple[int, str]], block_type: str, order_index: int) -> str:
    if heading_stack:
        parts = [f"h{level}/{title}" for level, title in heading_stack]
        return "/".join(parts) + f"/{block_type}/{order_index}"
    return f"root/{block_type}/{order_index}"


def persist_elements(
    db: Session, version: DocumentVersion, normalized: dict[str, Any]
) -> list[DocumentElement]:
    existing = list(
        db.scalars(
            select(DocumentElement)
            .where(DocumentElement.document_version_id == version.id)
            .order_by(DocumentElement.order_index)
        )
    )
    if existing:
        return existing

    elements: list[DocumentElement] = []
    heading_stack: list[tuple[int, DocumentElement]] = []

    for order_index, block in enumerate(normalized.get("blocks", [])):
        block_type = block.get("type", "other")
        element_type = _TYPE_MAP.get(block_type, ElementType.OTHER)
        level = block.get("level")
        text = block.get("text", "") or ""
        text_hash = sha256_text(text)

        if element_type == ElementType.HEADING and level is not None:
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()

        path_stack = [(lvl, (el.text or "")[:64]) for lvl, el in heading_stack]
        path = _element_path(path_stack, block_type, order_index)
        parent = heading_stack[-1][1] if heading_stack else None

        eid = deterministic_element_id(
            contract_id=version.contract_id,
            document_version_id=version.id,
            element_path=path,
            sequence_index=order_index,
            text_hash=text_hash,
        )

        element = DocumentElement(
            id=eid,
            contract_id=version.contract_id,
            document_version_id=version.id,
            parent=parent,
            element_type=element_type,
            element_path=path,
            order_index=order_index,
            text=text,
            meta={"level": level} if level is not None else {},
        )
        db.add(element)
        elements.append(element)

        if element_type == ElementType.HEADING and level is not None:
            heading_stack.append((level, element))

    db.flush()
    return elements
