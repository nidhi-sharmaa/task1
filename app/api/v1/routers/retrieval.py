"""Retrieval + evidence-ledger endpoints (contract-scoped)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_contract_id, get_db
from app.models.retrieval import Answer, AnswerCitation, EvidenceItem, PromptRun
from app.schemas.retrieval import (
    AnswerLedgerOut,
    AnswerRequest,
    AnswerResponse,
    CitationOut,
    EvidenceItemOut,
    RankedChunkOut,
    SearchRequest,
    SearchResponse,
)
from app.services.retrieval import service as retrieval_service
from app.services.retrieval.service import ContractAccessError

router = APIRouter(prefix="/retrieval", tags=["retrieval"])


def _ranked_to_out(ranked) -> list[RankedChunkOut]:
    return [
        RankedChunkOut(
            chunk_id=rc.chunk_id,
            document_id=rc.document_id,
            document_version_id=rc.document_version_id,
            score=rc.score,
            fts_score=rc.fts_score,
            vector_score=rc.vector_score,
            rank=rc.rank,
            retrieval_method=rc.retrieval_method,
            confidence=rc.confidence,
            page=rc.page,
            section=rc.section,
            classification=rc.classification,
            ingestion_source=rc.ingestion_source,
            freshness_at=rc.freshness_at,
            snippet=rc.snippet,
        )
        for rc in ranked
    ]


@router.post("/search", response_model=SearchResponse)
def search(
    payload: SearchRequest,
    contract_id: uuid.UUID = Depends(get_contract_id),
    db: Session = Depends(get_db),
) -> SearchResponse:
    """Hybrid search (FTS + Qdrant), merged + reranked. No LLM, no ledger write."""
    try:
        result = retrieval_service.retrieve(
            db,
            contract_id=contract_id,
            query=payload.query,
            top_k=payload.top_k,
            max_evidence=payload.max_evidence,
        )
    except ContractAccessError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return SearchResponse(
        query=result.query,
        results=_ranked_to_out(result.ranked),
        context=result.context,
        trace=result.trace,
    )


@router.post("/answer", response_model=AnswerResponse)
def answer(
    payload: AnswerRequest,
    contract_id: uuid.UUID = Depends(get_contract_id),
    db: Session = Depends(get_db),
) -> AnswerResponse:
    """Hybrid retrieval -> LLM answer -> persist the full evidence ledger."""
    try:
        result = retrieval_service.answer(
            db,
            contract_id=contract_id,
            query=payload.query,
            top_k=payload.top_k,
            max_evidence=payload.max_evidence,
            model=payload.model,
        )
    except ContractAccessError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return AnswerResponse(
        prompt_run_id=result.prompt_run_id,
        answer_id=result.answer_id,
        answer=result.answer_text,
        answer_type=result.answer_type.value,
        confidence=result.confidence,
        is_grounded=bool(result.evidence_ids),
        evidence_ids=result.evidence_ids,
        trace=result.trace,
    )


@router.get("/answers/{answer_id}", response_model=AnswerLedgerOut)
def get_answer_ledger(
    answer_id: uuid.UUID,
    contract_id: uuid.UUID = Depends(get_contract_id),
    db: Session = Depends(get_db),
) -> AnswerLedgerOut:
    """Read an answer with its citations, evidence items, and retrieval trace."""
    ans = db.get(Answer, answer_id)
    if ans is None or ans.contract_id != contract_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Answer not found")

    run = db.get(PromptRun, ans.prompt_run_id)
    citations = list(
        db.scalars(select(AnswerCitation).where(AnswerCitation.answer_id == ans.id))
    )
    evidence = list(
        db.scalars(
            select(EvidenceItem)
            .where(EvidenceItem.prompt_run_id == ans.prompt_run_id)
            .order_by(EvidenceItem.rank)
        )
    )
    return AnswerLedgerOut(
        id=ans.id,
        prompt_run_id=ans.prompt_run_id,
        text=ans.text,
        model=ans.model,
        confidence=ans.confidence,
        is_grounded=ans.is_grounded,
        created_at=ans.created_at,
        citations=[CitationOut.model_validate(c) for c in citations],
        evidence=[EvidenceItemOut.model_validate(e) for e in evidence],
        retrieval_trace=run.retrieval_trace if run else {},
    )
