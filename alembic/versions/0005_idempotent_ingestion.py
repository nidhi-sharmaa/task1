"""idempotent ingestion: state machine, canonical URI, evidence freshness

Revision ID: 0005_idempotent_ingestion
Revises: 0004_doc_delete_evidence
Create Date: 2026-06-09
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_idempotent_ingestion"
down_revision: Union[str, None] = "0004_doc_delete_evidence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INGESTION_STATES = (
    "queued", "fetching", "stored_original", "hashing", "existing_version_detected",
    "parsing_markitdown", "parsing_unstructured", "ocr_required", "ocr_running",
    "normalized", "elements_extracted", "chunking", "chunked", "embedding", "embedded",
    "fts_indexing", "vector_indexing", "indexed", "validation_running", "completed",
    "completed_no_change", "quarantined", "failed", "cancelled",
)

EVIDENCE_REVIEW = ("pending", "approved", "rejected")

NEW_ELEMENT_TYPES = (
    "title", "image", "email_header", "email_body", "email_attachment",
    "slide_text", "footnote", "metadata", "summary",
)


def upgrade() -> None:
    # Extend element_type check constraint by recreating the enum-like column.
    op.execute("ALTER TABLE document_elements DROP CONSTRAINT IF EXISTS ck_document_elements_element_type")
    op.alter_column(
        "document_elements",
        "element_type",
        existing_type=sa.String(length=64),
        type_=sa.Enum(*(
            "title", "heading", "paragraph", "list", "list_item", "table", "image",
            "figure", "caption", "code", "email_header", "email_body", "email_attachment",
            "slide_text", "footnote", "metadata", "summary", "other",
        ), name="element_type", native_enum=False, create_constraint=True, length=64),
        existing_nullable=False,
    )

    op.add_column("sources", sa.Column("canonical_uri", sa.String(length=1024), nullable=True))
    op.execute("UPDATE sources SET canonical_uri = 'upload://uploads' WHERE type = 'upload' AND canonical_uri IS NULL")
    op.create_index(op.f("ix_sources_canonical_uri"), "sources", ["canonical_uri"], unique=False)
    op.create_unique_constraint(
        "uq_sources_contract_type_canonical_uri", "sources", ["contract_id", "type", "canonical_uri"]
    )

    op.add_column("documents", sa.Column("canonical_uri", sa.String(length=1024), nullable=True))
    op.execute(
        "UPDATE documents SET canonical_uri = 'upload://' || lower(replace(source_item_id, '\\', '/')) "
        "WHERE canonical_uri IS NULL"
    )
    op.create_index(op.f("ix_documents_canonical_uri"), "documents", ["canonical_uri"], unique=False)

    op.add_column(
        "document_versions",
        sa.Column(
            "ingestion_state",
            sa.Enum(*INGESTION_STATES, name="ingestion_state", native_enum=False, create_constraint=True, length=64),
            nullable=True,
        ),
    )
    op.add_column("document_versions", sa.Column("chunking_policy_version", sa.String(length=32), nullable=True))
    op.create_index(op.f("ix_document_versions_ingestion_state"), "document_versions", ["ingestion_state"], unique=False)

    op.add_column("document_elements", sa.Column("element_path", sa.String(length=1024), nullable=True))

    op.add_column(
        "chunks",
        sa.Column("chunk_type", sa.String(length=64), server_default="text", nullable=False),
    )

    op.add_column("evidence_items", sa.Column("stale_reason", sa.String(length=64), nullable=True))
    op.add_column(
        "evidence_items",
        sa.Column(
            "review_status",
            sa.Enum(*EVIDENCE_REVIEW, name="evidence_review_status", native_enum=False, create_constraint=True, length=64),
            nullable=True,
        ),
    )

    op.create_table(
        "ingestion_run_events",
        sa.Column("document_version_id", sa.UUID(), nullable=False),
        sa.Column("sync_run_id", sa.UUID(), nullable=True),
        sa.Column("from_state", sa.String(length=64), nullable=True),
        sa.Column("to_state", sa.String(length=64), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("contract_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["contract_id"], ["contracts.id"], name=op.f("fk_ingestion_run_events_contract_id_contracts"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_version_id"], ["document_versions.id"], name=op.f("fk_ingestion_run_events_document_version_id_document_versions"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sync_run_id"], ["sync_runs.id"], name=op.f("fk_ingestion_run_events_sync_run_id_sync_runs"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingestion_run_events")),
    )
    op.create_index(op.f("ix_ingestion_run_events_contract_id"), "ingestion_run_events", ["contract_id"], unique=False)
    op.create_index(op.f("ix_ingestion_run_events_document_version_id"), "ingestion_run_events", ["document_version_id"], unique=False)
    op.create_index(op.f("ix_ingestion_run_events_sync_run_id"), "ingestion_run_events", ["sync_run_id"], unique=False)
    op.create_index(op.f("ix_ingestion_run_events_updated_at"), "ingestion_run_events", ["updated_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_ingestion_run_events_updated_at"), table_name="ingestion_run_events")
    op.drop_index(op.f("ix_ingestion_run_events_sync_run_id"), table_name="ingestion_run_events")
    op.drop_index(op.f("ix_ingestion_run_events_document_version_id"), table_name="ingestion_run_events")
    op.drop_index(op.f("ix_ingestion_run_events_contract_id"), table_name="ingestion_run_events")
    op.drop_table("ingestion_run_events")

    op.drop_column("evidence_items", "review_status")
    op.drop_column("evidence_items", "stale_reason")
    op.drop_column("chunks", "chunk_type")
    op.drop_column("document_elements", "element_path")
    op.drop_index(op.f("ix_document_versions_ingestion_state"), table_name="document_versions")
    op.drop_column("document_versions", "chunking_policy_version")
    op.drop_column("document_versions", "ingestion_state")
    op.drop_index(op.f("ix_documents_canonical_uri"), table_name="documents")
    op.drop_column("documents", "canonical_uri")
    op.drop_constraint("uq_sources_contract_type_canonical_uri", "sources", type_="unique")
    op.drop_index(op.f("ix_sources_canonical_uri"), table_name="sources")
    op.drop_column("sources", "canonical_uri")
