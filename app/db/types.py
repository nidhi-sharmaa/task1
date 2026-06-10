"""Shared column types and helpers used across models.

- ``uuid7`` provides time-ordered UUID primary keys (good index locality).
- ``pg_enum`` stores Python enums as VARCHAR + CHECK (portable, migration-safe).
- ``tsvector_column`` builds a PostgreSQL generated full-text-search column.
"""

from __future__ import annotations

import enum
import os
import time
import uuid
from typing import Any, TypeVar

from sqlalchemy import Computed
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import mapped_column

from app.core.config import settings

E = TypeVar("E", bound=enum.Enum)


def uuid7() -> uuid.UUID:
    """Generate a UUIDv7 (RFC 9562): 48-bit ms timestamp + random tail.

    Time-ordered values keep B-tree primary-key inserts append-friendly, which
    matters for the high-write ingestion tables.
    """
    unix_ms = time.time_ns() // 1_000_000
    rand = bytearray(os.urandom(10))
    b = bytearray(16)
    b[0:6] = unix_ms.to_bytes(6, "big")
    b[6:16] = rand
    b[6] = (b[6] & 0x0F) | 0x70  # version 7
    b[8] = (b[8] & 0x3F) | 0x80  # RFC 4122 variant
    return uuid.UUID(bytes=bytes(b))


def pg_enum(enum_cls: type[E], name: str) -> SAEnum:
    """Store an enum as a CHECK-constrained VARCHAR using member *values*.

    ``native_enum=False`` avoids fragile native PG ENUM ALTERs in migrations.
    """
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        length=64,
        create_constraint=True,  # emit a named CHECK (... IN (...)) for integrity
        values_callable=lambda e: [member.value for member in e],
        validate_strings=True,
    )


def tsvector_column(*source_columns: str) -> Any:
    """Create a STORED generated tsvector column over one or more text columns.

    The column is maintained by PostgreSQL itself, so it can never drift from
    its source text. Pair it with a GIN index in the model's ``__table_args__``.
    """
    expression = " || ' ' || ".join(f"coalesce({col}, '')" for col in source_columns)
    return mapped_column(
        TSVECTOR,
        Computed(f"to_tsvector('{settings.fts_config}', {expression})", persisted=True),
        nullable=True,
    )
