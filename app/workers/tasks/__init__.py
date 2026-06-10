"""Celery tasks: sync, parse, embed, generate.

Importing this package registers every task with the Celery app.
"""

from app.workers.tasks import embedding, indexing, ingestion, parsing  # noqa: F401

__all__ = ["ingestion", "parsing", "embedding", "indexing"]
