"""Retrieval orchestration.

    1. Validate contract access
    2. Run PostgreSQL FTS
    3. Run Qdrant semantic search
    4. Merge results
    5. Rerank
    6. Build context

``search`` returns ranked evidence + context. ``answer`` additionally calls the
LLM and writes the full evidence ledger (prompt_run, evidence_items, answer,
citations, retrieval trace).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.integrations.ollama.client import get_ollama
from app.models.contract import Contract
from app.models.enums import AnswerType
from app.services.retrieval import evidence as ledger
from app.services.retrieval import fts as fts_mod
from app.services.retrieval import qdrant_search
from app.services.retrieval.hybrid import build_context, merge_and_rerank
from app.services.retrieval.types import RankedChunk, RetrievalResult

logger = get_logger(__name__)


class ContractAccessError(Exception):
    """Raised when the contract scope is invalid."""


@dataclass
class AnswerResult:
    prompt_run_id: uuid.UUID
    answer_id: uuid.UUID
    answer_text: str
    answer_type: AnswerType
    confidence: float | None
    ranked: list[RankedChunk]
    evidence_ids: list[uuid.UUID]
    trace: dict


def _validate_contract(db: Session, contract_id: uuid.UUID) -> None:
    # Step 1: contract access. (Membership/role checks slot in here once auth
    # lands; for now we validate the contract exists and is usable.)
    contract = db.get(Contract, contract_id)
    if contract is None:
        raise ContractAccessError(f"contract {contract_id} not found")


def retrieve(
    db: Session,
    *,
    contract_id: uuid.UUID,
    query: str,
    top_k: int | None = None,
    max_evidence: int | None = None,
) -> RetrievalResult:
    _validate_contract(db, contract_id)
    top_k = top_k or settings.retrieval_top_k
    max_evidence = max_evidence or settings.retrieval_max_evidence

    t0 = time.perf_counter()
    fts_candidates = fts_mod.fts_search(db, contract_id=contract_id, query=query, limit=top_k)
    t_fts = time.perf_counter()
    vector_candidates, vtrace = qdrant_search.vector_search(
        contract_id=contract_id, query=query, limit=top_k
    )
    # Without FTS support, require stronger vector confidence to avoid false positives.
    if not fts_candidates and vector_candidates:
        best_vector = max((c.vector_score or 0.0) for c in vector_candidates)
        if best_vector < max(settings.retrieval_min_score, 0.15):
            vector_candidates = []
            vtrace = {**vtrace, "vector_hits": 0, "filtered_weak_vector": True}
    t_vec = time.perf_counter()

    ranked = merge_and_rerank(
        db, contract_id=contract_id, fts=fts_candidates, vector=vector_candidates
    )[:max_evidence]
    context = build_context(ranked)
    t_done = time.perf_counter()

    trace = {
        "query": query,
        "strategy": "hybrid_rrf",
        "weights": {"fts": settings.fts_weight, "vector": settings.vector_weight, "rrf_k": settings.rrf_k},
        "counts": {
            "fts": len(fts_candidates),
            "vector": len(vector_candidates),
            "merged": len(ranked),
        },
        "vector_trace": vtrace,
        "timings_ms": {
            "fts": round((t_fts - t0) * 1000, 1),
            "vector": round((t_vec - t_fts) * 1000, 1),
            "merge_rerank": round((t_done - t_vec) * 1000, 1),
            "total": round((t_done - t0) * 1000, 1),
        },
    }
    return RetrievalResult(query=query, ranked=ranked, context=context, trace=trace)


_ANSWER_PROMPT = (
    "You are a contract-scoped assistant. Use ONLY the provided evidence in the "
    "numbered context below. If the evidence is insufficient to answer the question, "
    "say so explicitly. Do not use outside knowledge. Do not invent facts. "
    "Do not invent citations. Cite sources inline with [n] when evidence supports "
    "your answer.\n\n"
    "Context:\n{context}\n\nQuestion: {question}\n\nAnswer:"
)

_INSUFFICIENT_EVIDENCE = (
    "Insufficient evidence: I could not find supporting documents in this contract "
    "to answer your question."
)


def answer(
    db: Session,
    *,
    contract_id: uuid.UUID,
    query: str,
    user_id: uuid.UUID | None = None,
    top_k: int | None = None,
    max_evidence: int | None = None,
    model: str | None = None,
) -> AnswerResult:
    result = retrieve(db, contract_id=contract_id, query=query, top_k=top_k, max_evidence=max_evidence)

    gen_model = model or settings.ollama_generation_model
    insufficient = not result.ranked
    answer_type = (
        AnswerType.INSUFFICIENT_EVIDENCE if insufficient else AnswerType.GROUNDED
    )
    if result.ranked:
        prompt = _ANSWER_PROMPT.format(context=result.context, question=query)
        t0 = time.perf_counter()
        answer_text = get_ollama().generate(prompt, model=gen_model)
        result.trace["timings_ms"]["generation"] = round((time.perf_counter() - t0) * 1000, 1)
    else:
        answer_text = _INSUFFICIENT_EVIDENCE
        result.trace["insufficient_evidence"] = True
        result.trace["answer_type"] = AnswerType.INSUFFICIENT_EVIDENCE.value
        result.trace["diagnostics"] = {
            "reason": "no_retrieval_hits",
            "fts_count": result.trace["counts"]["fts"],
            "vector_count": result.trace["counts"]["vector"],
        }

    run = ledger.write_prompt_run(
        db,
        contract_id=contract_id,
        query=query,
        model=gen_model,
        trace=result.trace,
        user_id=user_id,
        latency_ms=int(result.trace["timings_ms"]["total"]),
    )
    overall_conf = (
        round(sum(rc.confidence or 0 for rc in result.ranked) / len(result.ranked), 4)
        if result.ranked
        else 0.0
    )
    answer_row = ledger.write_answer(
        db,
        contract_id=contract_id,
        prompt_run_id=run.id,
        text=answer_text,
        model=gen_model,
        answer_type=answer_type,
        confidence=overall_conf,
    )
    evidence_items: list = []
    if result.ranked:
        evidence_items = ledger.record_evidence(
            db,
            contract_id=contract_id,
            prompt_run_id=run.id,
            answer_id=answer_row.id,
            ranked=result.ranked,
        )
        ledger.write_citations(
            db,
            contract_id=contract_id,
            answer_id=answer_row.id,
            evidence_items=evidence_items,
        )

    from app.models.enums import PromptStatus

    run.status = PromptStatus.SUCCEEDED
    db.commit()

    logger.info(
        "answer contract=%s run=%s evidence=%d type=%s",
        contract_id, run.id, len(evidence_items), answer_type.value,
    )
    return AnswerResult(
        prompt_run_id=run.id,
        answer_id=answer_row.id,
        answer_text=answer_text,
        answer_type=answer_type,
        confidence=overall_conf,
        ranked=result.ranked,
        evidence_ids=[e.id for e in evidence_items],
        trace=result.trace,
    )
