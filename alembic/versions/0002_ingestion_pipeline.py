"""ingestion pipeline: version lifecycle, supersession, stale flags

Adds the columns the ingestion pipeline needs to enforce idempotency and the
content-change (supersede) flow:
  * document_versions: status, processed-artifact storage keys, supersession
    pointer/timestamp, error.
  * chunks: is_stale flag (set when the owning version is superseded).
  * chunk_vectors: extend the status CHECK to allow 'stale'.

Revision ID: 0002_ingestion_pipeline
Revises: 634ab547c09c
Create Date: 2026-06-09
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_ingestion_pipeline"
down_revision: Union[str, None] = "634ab547c09c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

VERSION_STATUSES = (
    "pending",
    "parsing",
    "chunked",
    "embedding",
    "indexing",
    "complete",
    "superseded",
    "failed",
)


def upgrade() -> None:
    # --- document_versions ---------------------------------------------------
    op.add_column(
        "document_versions",
        sa.Column(
            "status",
            sa.String(length=64),
            server_default="pending",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_document_versions_version_status"),
        "document_versions",
        "status IN " + str(VERSION_STATUSES),
    )
    op.create_index(
        op.f("ix_document_versions_status"),
        "document_versions",
        ["status"],
        unique=False,
    )
    op.add_column(
        "document_versions",
        sa.Column("markdown_storage_key", sa.String(length=1024), nullable=True),
    )
    op.add_column(
        "document_versions",
        sa.Column("normalized_storage_key", sa.String(length=1024), nullable=True),
    )
    op.add_column(
        "document_versions",
        sa.Column("superseded_by_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "document_versions",
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "document_versions",
        sa.Column("error", sa.Text(), nullable=True),
    )
    op.create_foreign_key(
        "fk_document_versions_superseded_by_id_document_versions",
        "document_versions",
        "document_versions",
        ["superseded_by_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # --- chunks --------------------------------------------------------------
    op.add_column(
        "chunks",
        sa.Column(
            "is_stale",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.create_index(op.f("ix_chunks_is_stale"), "chunks", ["is_stale"], unique=False)

    # --- chunk_vectors: extend status CHECK to include 'stale' ---------------
    op.drop_constraint(
        op.f("ck_chunk_vectors_vector_status"), "chunk_vectors", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_chunk_vectors_vector_status"),
        "chunk_vectors",
        "status IN ('pending', 'indexed', 'stale', 'failed')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_chunk_vectors_vector_status"), "chunk_vectors", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_chunk_vectors_vector_status"),
        "chunk_vectors",
        "status IN ('pending', 'indexed', 'failed')",
    )

    op.drop_index(op.f("ix_chunks_is_stale"), table_name="chunks")
    op.drop_column("chunks", "is_stale")

    op.drop_constraint(
        "fk_document_versions_superseded_by_id_document_versions",
        "document_versions",
        type_="foreignkey",
    )
    op.drop_column("document_versions", "error")
    op.drop_column("document_versions", "superseded_at")
    op.drop_column("document_versions", "superseded_by_id")
    op.drop_column("document_versions", "normalized_storage_key")
    op.drop_column("document_versions", "markdown_storage_key")
    op.drop_index(op.f("ix_document_versions_status"), table_name="document_versions")
    op.drop_constraint(
        op.f("ck_document_versions_version_status"), "document_versions", type_="check"
    )
    op.drop_column("document_versions", "status")
