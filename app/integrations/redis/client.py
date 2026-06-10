"""Redis client and the primitives the pipeline relies on.

- ``distributed_lock`` serialises per-document ingestion so concurrent uploads
  of the same item cannot create duplicate versions.
- ``acquire_idempotency`` records a one-shot processing key (SET NX EX).
- ``stage_embeddings`` / ``pop_embeddings`` hand computed vectors from the
  embedding worker to the indexing worker without round-tripping through PG.
"""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Iterator

import redis as redis_lib

from app.core.config import settings


@lru_cache
def get_redis() -> "redis_lib.Redis":
    return redis_lib.Redis.from_url(settings.redis_dsn, decode_responses=True)


@contextmanager
def distributed_lock(name: str, timeout: int = 600, blocking_timeout: int = 30) -> Iterator[bool]:
    """Best-effort distributed lock. Yields True if acquired."""
    lock = get_redis().lock(f"lock:{name}", timeout=timeout, blocking_timeout=blocking_timeout)
    acquired = lock.acquire(blocking=True)
    try:
        yield acquired
    finally:
        if acquired:
            try:
                lock.release()
            except redis_lib.exceptions.LockError:
                pass


def acquire_idempotency(key: str, ttl: int | None = None) -> bool:
    """Return True if this is the first time we've seen ``key`` (SET NX EX)."""
    ttl = ttl or settings.idempotency_key_ttl_seconds
    return bool(get_redis().set(f"idem:{key}", "1", nx=True, ex=ttl))


def clear_idempotency(key: str) -> None:
    get_redis().delete(f"idem:{key}")


def _stage_key(version_id: uuid.UUID) -> str:
    return f"emb:{version_id}"


def stage_embeddings(version_id: uuid.UUID, items: list[dict[str, Any]]) -> None:
    """Stage computed embeddings for the indexing worker to consume."""
    get_redis().set(
        _stage_key(version_id),
        json.dumps(items),
        ex=settings.embedding_stage_ttl_seconds,
    )


def peek_embeddings(version_id: uuid.UUID) -> list[dict[str, Any]]:
    """Read staged embeddings without removing them (retry-safe)."""
    raw = get_redis().get(_stage_key(version_id))
    if raw is None:
        return []
    return json.loads(raw)


def clear_staged_embeddings(version_id: uuid.UUID) -> None:
    get_redis().delete(_stage_key(version_id))


def pop_embeddings(version_id: uuid.UUID) -> list[dict[str, Any]]:
    key = _stage_key(version_id)
    client = get_redis()
    raw = client.get(key)
    if raw is None:
        return []
    client.delete(key)
    return json.loads(raw)
