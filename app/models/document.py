"""Document, DocumentVersion, DocumentElement.

Idempotency lives here:
  * documents are unique per (contract_id, source_id, source_item_id)
  * versions are unique per (document_id, version_identifier) and also carry a
    content_hash for content-addressed dedup.
DocumentElement is a typed, ordered, self-referential node (GraphRAG-ready) and
carries a generated full-text-search vector.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text as sql_text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import ContractScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.types import pg_enum, tsvector_column
from app.models.enums import ElementType, IngestionState, VersionStatus

if TYPE_CHECKING:
    from app.models.chunk import Chunk
    from app.models.contract import Contract
    from app.models.source import Source, SyncRun


class Document(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        # Ingestion idempotency: one logical document per source item per contract.
        UniqueConstraint(
            "contract_id",
            "source_id",
            "source_item_id",
            name="uq_documents_contract_source_item",
        ),
        Index("ix_documents_title_fts", "title_search", postgresql_using="gin"),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sync_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("sync_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_item_id: Mapped[str] = mapped_column(String(512), nullable=False)
    # Stable normalized identity (contract_id + source_id + canonical_uri).
    canonical_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True, index=True)
    title: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Sensitivity/category label propagated into Qdrant payloads for filtering.
    classification: Mapped[str] = mapped_column(
        String(64), nullable=False, default="unclassified",
        server_default="unclassified", index=True,
    )
    # Circular FK to the current version; resolved with use_alter at DDL time.
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "document_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_documents_current_version_id_document_versions",
        ),
        nullable=True,
    )
    title_search: Mapped[str | None] = tsvector_column("title")

    contract: Mapped["Contract"] = relationship(back_populates="documents")
    source: Mapped["Source"] = relationship(back_populates="documents")
    sync_run: Mapped["SyncRun | None"] = relationship(back_populates="documents")
    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        foreign_keys="DocumentVersion.document_id",
    )
    current_version: Mapped["DocumentVersion | None"] = relationship(
        foreign_keys=[current_version_id],
        post_update=True,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class DocumentVersion(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        # Ingestion idempotency: a version identifier is unique within a document.
        UniqueConstraint(
            "document_id",
            "version_identifier",
            name="uq_document_versions_document_version_identifier",
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    version_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[VersionStatus] = mapped_column(
        pg_enum(VersionStatus, "version_status"),
        nullable=False,
        default=VersionStatus.PENDING,
        server_default=VersionStatus.PENDING.value,
        index=True,
    )
    # Object-storage keys for the three retained representations.
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)  # original file
    markdown_storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    normalized_storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    byte_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Supersession chain (content changed -> new version supersedes the old).
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    ingestion_state: Mapped[IngestionState | None] = mapped_column(
        pg_enum(IngestionState, "ingestion_state"),
        nullable=True,
        index=True,
    )
    chunking_policy_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=sql_text("'{}'::jsonb")
    )

    contract: Mapped["Contract"] = relationship()
    document: Mapped["Document"] = relationship(
        back_populates="versions", foreign_keys=[document_id]
    )
    superseded_by: Mapped["DocumentVersion | None"] = relationship(
        remote_side="DocumentVersion.id", foreign_keys=[superseded_by_id]
    )
    elements: Mapped[list["DocumentElement"]] = relationship(
        back_populates="document_version", cascade="all, delete-orphan"
    )
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document_version", cascade="all, delete-orphan"
    )


class DocumentElement(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "document_elements"
    __table_args__ = (
        Index("ix_document_elements_text_fts", "text_search", postgresql_using="gin"),
        Index("ix_document_elements_version_order", "document_version_id", "order_index"),
    )

    document_version_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_element_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_elements.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    element_type: Mapped[ElementType] = mapped_column(
        pg_enum(ElementType, "element_type"), nullable=False
    )
    element_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=sql_text("'{}'::jsonb")
    )
    text_search: Mapped[str | None] = tsvector_column("text")

    contract: Mapped["Contract"] = relationship()
    document_version: Mapped["DocumentVersion"] = relationship(back_populates="elements")
    parent: Mapped["DocumentElement | None"] = relationship(
        back_populates="children", remote_side="DocumentElement.id"
    )
    children: Mapped[list["DocumentElement"]] = relationship(
        back_populates="parent", cascade="all, delete-orphan"
    )
    chunks: Mapped[list["Chunk"]] = relationship(back_populates="element")
