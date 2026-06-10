"""Pydantic schemas for retrieval + the evidence ledger."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


# --- Requests ---------------------------------------------------------------

class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int | None = Field(default=None, ge=1, le=100)
    max_evidence: int | None = Field(default=None, ge=1, le=100)


class AnswerRequest(SearchRequest):
    model: str | None = None


# --- Result fragments -------------------------------------------------------

class RankedChunkOut(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID | None
    document_version_id: uuid.UUID | None
    score: float
    fts_score: float | None
    vector_score: float | None
    rank: int
    retrieval_method: str
    confidence: float | None
    page: int | None
    section: str | None
    classification: str | None
    ingestion_source: str | None
    freshness_at: datetime | None
    snippet: str | None


class SearchResponse(BaseModel):
    query: str
    results: list[RankedChunkOut]
    context: str
    trace: dict


class AnswerResponse(BaseModel):
    prompt_run_id: uuid.UUID
    answer_id: uuid.UUID
    answer: str
    answer_type: str
    confidence: float | None
    is_grounded: bool
    evidence_ids: list[uuid.UUID]
    trace: dict


# --- Ledger read models -----------------------------------------------------

class EvidenceItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    chunk_id: uuid.UUID | None
    document_id: uuid.UUID | None
    document_version_id: uuid.UUID | None
    page: int | None
    section: str | None
    score: float
    fts_score: float | None
    vector_score: float | None
    rank: int
    retrieval_method: str
    confidence: float | None
    freshness_at: datetime | None
    snippet: str | None
    is_stale: bool = False
    stale_reason: str | None = None


class CitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    evidence_item_id: uuid.UUID
    answer_span: dict | None


class AnswerLedgerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    prompt_run_id: uuid.UUID
    text: str
    model: str | None
    confidence: float | None
    is_grounded: bool
    created_at: datetime
    citations: list[CitationOut]
    evidence: list[EvidenceItemOut]
    retrieval_trace: dict
