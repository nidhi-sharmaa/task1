"""parser_worker — convert -> normalize -> elements -> chunks (queue: parsing)."""

from __future__ import annotations

import uuid

from app.services.parsing.service import parse_version
from app.workers.celery_app import celery
from app.workers.tasks.base import logger, mark_failed, session_scope


@celery.task(name="snap.parsing.parse_document", bind=True)
def parse_document(self, version_id: str) -> str:  # noqa: ANN001
    try:
        with session_scope() as db:
            result = parse_version(db, uuid.UUID(version_id))
        logger.info("parse_document done version=%s chunks=%d", version_id, result.chunk_count)
        return version_id
    except Exception as exc:  # noqa: BLE001
        mark_failed(version_id, exc)
        raise
