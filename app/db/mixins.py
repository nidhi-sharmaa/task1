"""Reusable declarative mixins.

Every domain entity composes these to guarantee the platform invariants:
a UUIDv7 primary key, audit timestamps, and (for scoped entities) a mandatory,
indexed ``contract_id`` that enforces tenant isolation at the schema level.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.db.types import uuid7


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid7,
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    # Indexed on every table to satisfy time-ordered listing / sync queries.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        index=True,
    )


class ContractScopedMixin:
    """Adds the tenant boundary column. ``declared_attr`` ensures each table
    gets its own FK + index rather than sharing one column object."""

    @declared_attr
    def contract_id(cls) -> Mapped[uuid.UUID]:  # noqa: N805
        return mapped_column(
            PGUUID(as_uuid=True),
            ForeignKey("contracts.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
