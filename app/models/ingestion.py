"""Sync run event model — append-only ingestion state transition log."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, String, Text, text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import ContractScopedMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.document import DocumentVersion
    from app.models.source import SyncRun


class SyncRunEvent(UUIDPrimaryKeyMixin, ContractScopedMixin, Base):
    __tablename__ = "sync_run_events"

    sync_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("sync_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    document_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    previous_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    new_status: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=sql_text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=sql_text("(CURRENT_TIMESTAMP)"),
        nullable=False,
    )

    document_version: Mapped["DocumentVersion | None"] = relationship()
    sync_run: Mapped["SyncRun | None"] = relationship()


# Backward-compatible alias used by earlier migrations/tests.
IngestionRunEvent = SyncRunEvent
