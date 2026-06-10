"""PostgreSQL full-text search over chunks (contract-scoped).

Uses the STORED generated ``chunks.text_search`` tsvector + a GIN index, ranked
with ``ts_rank_cd``. Stale chunks (from superseded versions) are excluded, and
``contract_id`` filtering is mandatory.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chunk import Chunk
from app.models.document import Document, DocumentVersion
from app.services.retrieval.types import Candidate


def fts_search(
    db: Session, *, contract_id: uuid.UUID, query: str, limit: int
) -> list[Candidate]:
    if not query.strip():
        return []

    # websearch_to_tsquery accepts free-form user input safely.
    tsquery = func.websearch_to_tsquery(settings.fts_config, query)
    rank = func.ts_rank_cd(Chunk.text_search, tsquery)

    stmt = (
        select(Chunk.id, rank.label("score"))
        .join(DocumentVersion, Chunk.document_version_id == DocumentVersion.id)
        .join(Document, DocumentVersion.document_id == Document.id)
        .where(
            Chunk.contract_id == contract_id,        # mandatory tenant filter
            Chunk.is_stale.is_(False),
            Document.deleted_at.is_(None),
            Chunk.text_search.op("@@")(tsquery),
        )
        .order_by(rank.desc())
        .limit(limit)
    )

    candidates: list[Candidate] = []
    for position, (chunk_id, score) in enumerate(db.execute(stmt).all()):
        candidates.append(
            Candidate(chunk_id=chunk_id, fts_score=float(score), fts_rank=position)
        )
    return candidates
