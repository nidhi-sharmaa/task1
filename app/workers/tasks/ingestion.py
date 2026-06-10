"""ingestion_worker — orchestration and finalize/supersede (queue: ingestion)."""

from __future__ import annotations

import uuid

from celery import chain

from app.services.indexing.service import purge_points
from app.services.ingestion.service import finalize
from app.workers.celery_app import celery
from app.workers.tasks.base import logger, mark_failed, session_scope


@celery.task(name="snap.ingestion.ingest_document", bind=True)
def ingest_document(self, version_id: str) -> str:  # noqa: ANN001
    """Kick off the processing pipeline for a freshly intaken version.

    Upload -> Queue -> [Parse -> Normalize -> Chunk] -> Embed -> Index -> Complete
    """
    logger.info("ingest_document dispatch version=%s", version_id)
    chain(
        parse_document.si(version_id),
        embed_document.si(version_id),
        index_document.si(version_id),
        finalize_document.si(version_id),
    ).apply_async()
    return version_id


@celery.task(name="snap.ingestion.finalize_document", bind=True)
def finalize_document(self, version_id: str) -> str:  # noqa: ANN001
    """Promote to current, supersede the previous version, purge stale vectors."""
    try:
        with session_scope() as db:
            result = finalize(db, version_id=uuid.UUID(version_id))
        # Remove the superseded version's vectors from Qdrant (rows stay, flagged stale).
        purge_points(result.contract_id, result.stale_point_ids)
        logger.info(
            "finalized version=%s superseded=%s purged=%d",
            version_id, result.superseded_version_id, len(result.stale_point_ids),
        )
        return version_id
    except Exception as exc:  # noqa: BLE001
        mark_failed(version_id, exc)
        raise


# Re-exported so the chain references in this module resolve. The actual task
# bodies live in their stage modules.
from app.workers.tasks.embedding import embed_document  # noqa: E402
from app.workers.tasks.indexing import index_document  # noqa: E402
from app.workers.tasks.parsing import parse_document  # noqa: E402
