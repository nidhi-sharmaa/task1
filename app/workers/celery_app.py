"""Celery application.

Each pipeline stage has a dedicated queue so the four logical workers
(ingestion, parser, embedding, indexing) can be scaled independently:

    ingestion  -> orchestration, finalize/supersede
    parsing    -> convert -> normalize -> elements -> chunks
    embedding  -> Ollama embeddings (compute)
    indexing   -> Qdrant upsert + completion
"""

from __future__ import annotations

from celery import Celery

from app.core.config import settings

celery = Celery("snap")

celery.conf.update(
    broker_url=settings.celery_broker_url,
    result_backend=settings.celery_result_backend,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    task_time_limit=settings.celery_task_time_limit,
    task_soft_time_limit=settings.celery_task_soft_time_limit,
    task_default_queue="default",
    result_extended=True,
    task_routes={
        "snap.ingestion.*": {"queue": "ingestion"},
        "snap.parsing.*": {"queue": "parsing"},
        "snap.embedding.*": {"queue": "embedding"},
        "snap.indexing.*": {"queue": "indexing"},
    },
)

# Import task modules so they register with the app.
celery.autodiscover_tasks(
    [
        "app.workers.tasks.ingestion",
        "app.workers.tasks.parsing",
        "app.workers.tasks.embedding",
        "app.workers.tasks.indexing",
    ]
)


@celery.on_after_configure.connect
def _import_tasks(sender, **_kwargs):  # noqa: ANN001
    # Ensure tasks are imported even when autodiscover misses them.
    from app.workers import tasks  # noqa: F401
