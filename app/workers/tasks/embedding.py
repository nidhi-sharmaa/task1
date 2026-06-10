"""embedding_worker — compute embeddings via Ollama (queue: embedding)."""

from __future__ import annotations

import uuid

from app.services.embedding.service import embed_version
from app.workers.celery_app import celery
from app.workers.tasks.base import logger, mark_failed, session_scope


@celery.task(
    name="snap.embedding.embed_document",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def embed_document(self, version_id: str) -> str:  # noqa: ANN001
    try:
        with session_scope() as db:
            result = embed_version(db, uuid.UUID(version_id))
        logger.info("embed_document done version=%s embedded=%d", version_id, result.embedded)
        return version_id
    except Exception as exc:  # noqa: BLE001
        # Only mark FAILED once retries are exhausted.
        if self.request.retries >= self.max_retries:
            mark_failed(version_id, exc)
        raise
