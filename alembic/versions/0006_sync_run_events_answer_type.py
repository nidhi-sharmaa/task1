"""sync_run_events rename + answer_type

Revision ID: 0006_sync_run_events
Revises: 0005_idempotent_ingestion
Create Date: 2026-06-09
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_sync_run_events"
down_revision: Union[str, None] = "0005_idempotent_ingestion"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ANSWER_TYPES = ("grounded", "insufficient_evidence")


def upgrade() -> None:
    op.rename_table("ingestion_run_events", "sync_run_events")
    op.alter_column("sync_run_events", "from_state", new_column_name="previous_status")
    op.alter_column("sync_run_events", "to_state", new_column_name="new_status")
    op.alter_column("sync_run_events", "detail", new_column_name="message")
    op.drop_index("ix_ingestion_run_events_updated_at", table_name="sync_run_events")
    op.drop_column("sync_run_events", "updated_at")

    op.add_column(
        "answers",
        sa.Column(
            "answer_type",
            sa.Enum(*ANSWER_TYPES, name="answer_type", native_enum=False, create_constraint=True, length=64),
            server_default="grounded",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("answers", "answer_type")
    op.add_column(
        "sync_run_events",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
    )
    op.create_index("ix_ingestion_run_events_updated_at", "sync_run_events", ["updated_at"], unique=False)
    op.alter_column("sync_run_events", "message", new_column_name="detail")
    op.alter_column("sync_run_events", "new_status", new_column_name="to_state")
    op.alter_column("sync_run_events", "previous_status", new_column_name="from_state")
    op.rename_table("sync_run_events", "ingestion_run_events")
