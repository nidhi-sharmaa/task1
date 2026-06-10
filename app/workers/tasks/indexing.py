"""indexing_worker — upsert vectors into Qdrant (queue: indexing)."""

from __future__ import annotations

import uuid

from app.services.indexing.service import index_version
from app.workers.celery_app import celery
from app.workers.tasks.base import logger, mark_failed, session_scope


@celery.task(
    name="snap.indexing.index_document",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def index_document(self, version_id: str) -> str:  # noqa: ANN001
    try:
        with session_scope() as db:
            result = index_version(db, uuid.UUID(version_id))
        logger.info("index_document done version=%s indexed=%d", version_id, result.indexed)
        return version_id
    except Exception as exc:  # noqa: BLE001
        if self.request.retries >= self.max_retries:
            mark_failed(version_id, exc)
        raise
