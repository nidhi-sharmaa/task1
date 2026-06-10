"""Chunk and ChunkVector.

Chunks are retrieval-sized units; idempotency is enforced by the unique
(document_version_id, chunk_hash). ChunkVector is the 1:1 pointer into Qdrant
(the embedding itself lives in the vector store, not in Postgres).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text as sql_text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import ContractScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.types import pg_enum, tsvector_column
from app.models.enums import VectorStatus

if TYPE_CHECKING:
    from app.models.contract import Contract
    from app.models.document import DocumentElement, DocumentVersion
    from app.models.retrieval import EvidenceItem


class Chunk(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "chunks"
    __table_args__ = (
        # Ingestion idempotency: identical chunk content is stored once per version.
        UniqueConstraint(
            "document_version_id",
            "chunk_hash",
            name="uq_chunks_document_version_chunk_hash",
        ),
        Index("ix_chunks_text_fts", "text_search", postgresql_using="gin"),
    )

    document_version_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    element_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_elements.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunk_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="text", server_default="text"
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # Set when the owning version is superseded; stale chunks are excluded from
    # retrieval and their vectors are removed from Qdrant.
    is_stale: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sql_text("false"), index=True
    )
    text_search: Mapped[str | None] = tsvector_column("text")

    contract: Mapped["Contract"] = relationship()
    document_version: Mapped["DocumentVersion"] = relationship(back_populates="chunks")
    element: Mapped["DocumentElement | None"] = relationship(back_populates="chunks")
    vector: Mapped["ChunkVector | None"] = relationship(
        back_populates="chunk", cascade="all, delete-orphan", uselist=False
    )
    evidence_items: Mapped[list["EvidenceItem"]] = relationship(back_populates="chunk")


class ChunkVector(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "chunk_vectors"

    chunk_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("chunks.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,  # 1:1 with chunk
    )
    collection: Mapped[str] = mapped_column(String(255), nullable=False)
    point_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(255), nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[VectorStatus] = mapped_column(
        pg_enum(VectorStatus, "vector_status"),
        nullable=False,
        default=VectorStatus.PENDING,
        server_default=VectorStatus.PENDING.value,
        index=True,
    )
    indexed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    contract: Mapped["Contract"] = relationship()
    chunk: Mapped["Chunk"] = relationship(back_populates="vector")
