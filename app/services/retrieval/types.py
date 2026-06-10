"""Shared retrieval data types."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field


@dataclass
class Candidate:
    """A single retrieved chunk from one retrieval source."""

    chunk_id: uuid.UUID
    fts_score: float | None = None
    vector_score: float | None = None
    fts_rank: int | None = None
    vector_rank: int | None = None


@dataclass
class RankedChunk:
    """A merged + reranked result, hydrated with provenance for the ledger."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID | None
    document_version_id: uuid.UUID | None
    text: str
    score: float                      # final fused/reranked score
    fts_score: float | None = None
    vector_score: float | None = None
    rank: int = 0
    retrieval_method: str = "hybrid"  # fts | vector | hybrid
    confidence: float | None = None
    page: int | None = None
    section: str | None = None
    classification: str | None = None
    ingestion_source: str | None = None
    freshness_at: object | None = None  # datetime
    snippet: str | None = None


@dataclass
class RetrievalResult:
    query: str
    ranked: list[RankedChunk]
    context: str
    trace: dict = field(default_factory=dict)
