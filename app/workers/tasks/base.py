"""Shared helpers for Celery tasks."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models.enums import VersionStatus
from app.services.ingestion.service import set_status

logger = get_logger("worker")


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def mark_failed(version_id: str, exc: Exception) -> None:
    """Best-effort transition of a version to FAILED (own session)."""
    try:
        with session_scope() as db:
            set_status(db, uuid.UUID(version_id), VersionStatus.FAILED, error=str(exc)[:2000])
    except Exception:  # noqa: BLE001
        logger.exception("could not mark version %s failed", version_id)
