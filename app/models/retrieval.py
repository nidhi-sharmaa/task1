"""PromptRun, EvidenceItem, Answer, AnswerCitation.

Evidence-based retrieval: a PromptRun retrieves EvidenceItems (chunk + score +
span); an Answer must bind to that evidence through AnswerCitations. An answer
with no citation is, by definition, ungrounded.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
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
from app.models.enums import AnswerType, EvidenceReviewStatus, PromptKind, PromptStatus

if TYPE_CHECKING:
    from app.models.chunk import Chunk
    from app.models.contract import Contract
    from app.models.drafting import Draft
    from app.models.user import User


class PromptRun(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "prompt_runs"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    kind: Mapped[PromptKind] = mapped_column(pg_enum(PromptKind, "prompt_kind"), nullable=False)
    input_text: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sql_text("'{}'::jsonb")
    )
    retrieval_strategy: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[PromptStatus] = mapped_column(
        pg_enum(PromptStatus, "prompt_status"),
        nullable=False,
        default=PromptStatus.CREATED,
        server_default=PromptStatus.CREATED.value,
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sql_text("'{}'::jsonb")
    )
    # Full retrieval trace: query, per-source candidates, fusion weights, timings.
    retrieval_trace: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sql_text("'{}'::jsonb")
    )

    contract: Mapped["Contract"] = relationship(back_populates="prompt_runs")
    user: Mapped["User | None"] = relationship()
    evidence_items: Mapped[list["EvidenceItem"]] = relationship(
        back_populates="prompt_run", cascade="all, delete-orphan"
    )
    answers: Mapped[list["Answer"]] = relationship(
        back_populates="prompt_run", cascade="all, delete-orphan"
    )
    drafts: Mapped[list["Draft"]] = relationship(back_populates="prompt_run")


class EvidenceItem(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "evidence_items"

    prompt_run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("prompt_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("chunks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Provenance (denormalised so evidence survives chunk/version deletion).
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    document_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Scores: final (fused/reranked) plus per-source for transparency.
    score: Mapped[float] = mapped_column(Float, nullable=False)
    fts_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    vector_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    retrieval_method: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="hybrid"
    )
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Content freshness: when the cited version was ingested.
    freshness_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    span: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Set when the cited version/document is superseded or the document is deleted.
    is_stale: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sql_text("false"), index=True
    )
    stale_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_status: Mapped[EvidenceReviewStatus | None] = mapped_column(
        pg_enum(EvidenceReviewStatus, "evidence_review_status"),
        nullable=True,
    )

    contract: Mapped["Contract"] = relationship()
    prompt_run: Mapped["PromptRun"] = relationship(back_populates="evidence_items")
    chunk: Mapped["Chunk | None"] = relationship(back_populates="evidence_items")
    citations: Mapped[list["AnswerCitation"]] = relationship(
        back_populates="evidence_item", cascade="all, delete-orphan"
    )


class Answer(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "answers"
    __table_args__ = (
        Index("ix_answers_text_fts", "text_search", postgresql_using="gin"),
    )

    prompt_run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("prompt_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_grounded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sql_text("false")
    )
    answer_type: Mapped[AnswerType] = mapped_column(
        pg_enum(AnswerType, "answer_type"),
        nullable=False,
        default=AnswerType.GROUNDED,
        server_default=AnswerType.GROUNDED.value,
    )
    text_search: Mapped[str | None] = tsvector_column("text")

    contract: Mapped["Contract"] = relationship()
    prompt_run: Mapped["PromptRun"] = relationship(back_populates="answers")
    citations: Mapped[list["AnswerCitation"]] = relationship(
        back_populates="answer", cascade="all, delete-orphan"
    )


class AnswerCitation(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "answer_citations"
    __table_args__ = (
        UniqueConstraint(
            "answer_id", "evidence_item_id", name="uq_answer_citations_answer_evidence"
        ),
    )

    answer_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("answers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    evidence_item_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("evidence_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    answer_span: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    contract: Mapped["Contract"] = relationship()
    answer: Mapped["Answer"] = relationship(back_populates="citations")
    evidence_item: Mapped["EvidenceItem"] = relationship(back_populates="citations")
