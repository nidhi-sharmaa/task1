"""Run the ingestion pipeline synchronously in integration tests."""

from __future__ import annotations

import time
import uuid

from sqlalchemy.orm import Session

from app.models.document import DocumentVersion
from app.models.enums import VersionStatus
from app.workers.tasks.embedding import embed_document
from app.workers.tasks.indexing import index_document
from app.workers.tasks.ingestion import finalize_document
from app.workers.tasks.parsing import parse_document


def run_ingestion_pipeline(version_id: str | uuid.UUID) -> None:
    version_id = str(version_id)
    parse_document(version_id)
    embed_document(version_id)
    index_document(version_id)
    finalize_document(version_id)


def wait_for_version(
    db: Session,
    version_id: uuid.UUID,
    *,
    timeout_seconds: float = 120.0,
    poll_interval: float = 0.25,
) -> DocumentVersion:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        db.expire_all()
        version = db.get(DocumentVersion, version_id)
        if version is None:
            raise AssertionError(f"version {version_id} not found")
        if version.status in (VersionStatus.COMPLETE, VersionStatus.FAILED):
            if version.status == VersionStatus.FAILED:
                raise AssertionError(f"version {version_id} failed: {version.error}")
            return version
        time.sleep(poll_interval)
    raise TimeoutError(f"version {version_id} did not complete within {timeout_seconds}s")
