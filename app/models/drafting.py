"""Template, Draft, Review — template-driven generation and human review."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import ContractScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.types import pg_enum, tsvector_column
from app.models.enums import DraftStatus, ReviewDecision, ReviewSubject

if TYPE_CHECKING:
    from app.models.contract import Contract
    from app.models.retrieval import PromptRun
    from app.models.user import User


class Template(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "templates"
    __table_args__ = (
        UniqueConstraint("contract_id", "name", "version", name="uq_templates_contract_name_version"),
        Index("ix_templates_body_fts", "body_search", postgresql_using="gin"),
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    variables: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    body_search: Mapped[str | None] = tsvector_column("name", "body")

    contract: Mapped["Contract"] = relationship(back_populates="templates")
    drafts: Mapped[list["Draft"]] = relationship(back_populates="template")


class Draft(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    __tablename__ = "drafts"
    __table_args__ = (
        Index("ix_drafts_content_fts", "content_search", postgresql_using="gin"),
    )

    template_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("templates.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    prompt_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("prompt_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[DraftStatus] = mapped_column(
        pg_enum(DraftStatus, "draft_status"),
        nullable=False,
        default=DraftStatus.DRAFT,
        server_default=DraftStatus.DRAFT.value,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    content_search: Mapped[str | None] = tsvector_column("title", "content")

    contract: Mapped["Contract"] = relationship(back_populates="drafts")
    template: Mapped["Template | None"] = relationship(back_populates="drafts")
    prompt_run: Mapped["PromptRun | None"] = relationship(back_populates="drafts")
    created_by_user: Mapped["User | None"] = relationship(foreign_keys=[created_by])
    reviews: Mapped[list["Review"]] = relationship(
        primaryjoin="and_(Review.subject_type == 'draft', "
        "foreign(Review.subject_id) == Draft.id)",
        viewonly=True,
    )


class Review(UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base):
    """Human review of a draft or an answer.

    ``subject_type`` + ``subject_id`` form a lightweight polymorphic reference
    (no hard FK, since the target table varies). Integrity is enforced in the
    service layer.
    """

    __tablename__ = "reviews"
    __table_args__ = (
        Index("ix_reviews_subject", "contract_id", "subject_type", "subject_id"),
    )

    subject_type: Mapped[ReviewSubject] = mapped_column(
        pg_enum(ReviewSubject, "review_subject"), nullable=False
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    decision: Mapped[ReviewDecision] = mapped_column(
        pg_enum(ReviewDecision, "review_decision"), nullable=False
    )
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    contract: Mapped["Contract"] = relationship()
    reviewer: Mapped["User | None"] = relationship()
