"""retrieval + evidence ledger

  * documents.classification — sensitivity/category label (propagated to Qdrant).
  * prompt_runs.retrieval_trace — full hybrid-retrieval trace.
  * evidence_items — provenance + scoring fields for the evidence ledger.

Revision ID: 0003_retrieval_evidence
Revises: 0002_ingestion_pipeline
Create Date: 2026-06-09
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_retrieval_evidence"
down_revision: Union[str, None] = "0002_ingestion_pipeline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- documents.classification -------------------------------------------
    op.add_column(
        "documents",
        sa.Column(
            "classification",
            sa.String(length=64),
            server_default="unclassified",
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_documents_classification"), "documents", ["classification"], unique=False
    )

    # --- prompt_runs.retrieval_trace ----------------------------------------
    op.add_column(
        "prompt_runs",
        sa.Column(
            "retrieval_trace",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )

    # --- evidence_items: provenance + scores --------------------------------
    op.add_column("evidence_items", sa.Column("document_id", sa.UUID(), nullable=True))
    op.add_column("evidence_items", sa.Column("document_version_id", sa.UUID(), nullable=True))
    op.add_column("evidence_items", sa.Column("page", sa.Integer(), nullable=True))
    op.add_column("evidence_items", sa.Column("section", sa.String(length=1024), nullable=True))
    op.add_column("evidence_items", sa.Column("fts_score", sa.Float(), nullable=True))
    op.add_column("evidence_items", sa.Column("vector_score", sa.Float(), nullable=True))
    op.add_column(
        "evidence_items",
        sa.Column("retrieval_method", sa.String(length=16), server_default="hybrid", nullable=False),
    )
    op.add_column("evidence_items", sa.Column("confidence", sa.Float(), nullable=True))
    op.add_column(
        "evidence_items", sa.Column("freshness_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        op.f("ix_evidence_items_document_id"), "evidence_items", ["document_id"], unique=False
    )
    op.create_foreign_key(
        "fk_evidence_items_document_id_documents",
        "evidence_items",
        "documents",
        ["document_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_evidence_items_document_version_id_document_versions",
        "evidence_items",
        "document_versions",
        ["document_version_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_evidence_items_document_version_id_document_versions",
        "evidence_items",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_evidence_items_document_id_documents", "evidence_items", type_="foreignkey"
    )
    op.drop_index(op.f("ix_evidence_items_document_id"), table_name="evidence_items")
    op.drop_column("evidence_items", "freshness_at")
    op.drop_column("evidence_items", "confidence")
    op.drop_column("evidence_items", "retrieval_method")
    op.drop_column("evidence_items", "vector_score")
    op.drop_column("evidence_items", "fts_score")
    op.drop_column("evidence_items", "section")
    op.drop_column("evidence_items", "page")
    op.drop_column("evidence_items", "document_version_id")
    op.drop_column("evidence_items", "document_id")

    op.drop_column("prompt_runs", "retrieval_trace")

    op.drop_index(op.f("ix_documents_classification"), table_name="documents")
    op.drop_column("documents", "classification")
