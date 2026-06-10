"""document soft-delete + evidence staleness

Revision ID: 0004_doc_delete_evidence
Revises: 0003_retrieval_evidence
Create Date: 2026-06-09
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_doc_delete_evidence"
down_revision: Union[str, None] = "0003_retrieval_evidence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(op.f("ix_documents_deleted_at"), "documents", ["deleted_at"], unique=False)

    op.add_column(
        "evidence_items",
        sa.Column(
            "is_stale",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_evidence_items_is_stale"), "evidence_items", ["is_stale"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_evidence_items_is_stale"), table_name="evidence_items")
    op.drop_column("evidence_items", "is_stale")

    op.drop_index(op.f("ix_documents_deleted_at"), table_name="documents")
    op.drop_column("documents", "deleted_at")
