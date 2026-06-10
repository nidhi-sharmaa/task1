"""Evidence ledger writer with deterministic evidence IDs."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models.enums import AnswerType, PromptKind, PromptStatus
from app.models.retrieval import Answer, AnswerCitation, EvidenceItem, PromptRun
from app.services.ingestion.identity import evidence_id, sha256_text
from app.services.retrieval.types import RankedChunk


@dataclass
class LedgerResult:
    prompt_run_id: uuid.UUID
    answer_id: uuid.UUID
    evidence_ids: list[uuid.UUID]


def write_prompt_run(
    db: Session,
    *,
    contract_id: uuid.UUID,
    query: str,
    model: str | None,
    trace: dict,
    user_id: uuid.UUID | None = None,
    kind: PromptKind = PromptKind.QA,
    latency_ms: int | None = None,
) -> PromptRun:
    run = PromptRun(
        contract_id=contract_id,
        user_id=user_id,
        kind=kind,
        input_text=query,
        model=model,
        retrieval_strategy="hybrid",
        status=PromptStatus.RUNNING,
        latency_ms=latency_ms,
        retrieval_trace=trace,
    )
    db.add(run)
    db.flush()
    return run


def write_answer(
    db: Session,
    *,
    contract_id: uuid.UUID,
    prompt_run_id: uuid.UUID,
    text: str,
    model: str | None,
    answer_type: AnswerType,
    confidence: float | None = None,
) -> Answer:
    answer = Answer(
        contract_id=contract_id,
        prompt_run_id=prompt_run_id,
        text=text,
        model=model,
        confidence=confidence,
        is_grounded=answer_type == AnswerType.GROUNDED,
        answer_type=answer_type,
    )
    db.add(answer)
    db.flush()
    return answer


def record_evidence(
    db: Session,
    *,
    contract_id: uuid.UUID,
    prompt_run_id: uuid.UUID,
    answer_id: uuid.UUID,
    ranked: list[RankedChunk],
) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for rc in ranked:
        locator = {"page": rc.page, "section": rc.section}
        locator_json = json.dumps(locator, sort_keys=True)
        snippet = rc.snippet or ""
        eid = evidence_id(
            contract_id=contract_id,
            answer_id=answer_id,
            source_chunk_id=rc.chunk_id,
            locator_json=locator_json,
            quoted_text_hash=sha256_text(snippet),
        )
        item = EvidenceItem(
            id=eid,
            contract_id=contract_id,
            prompt_run_id=prompt_run_id,
            chunk_id=rc.chunk_id,
            document_id=rc.document_id,
            document_version_id=rc.document_version_id,
            page=rc.page,
            section=rc.section,
            score=rc.score,
            fts_score=rc.fts_score,
            vector_score=rc.vector_score,
            rank=rc.rank,
            retrieval_method=rc.retrieval_method,
            confidence=rc.confidence,
            freshness_at=rc.freshness_at,
            snippet=snippet,
            span=locator,
        )
        db.add(item)
        items.append(item)
    db.flush()
    return items


def write_citations(
    db: Session,
    *,
    contract_id: uuid.UUID,
    answer_id: uuid.UUID,
    evidence_items: list[EvidenceItem],
    cited_indexes: list[int] | None = None,
) -> None:
    if cited_indexes is None:
        cited = list(enumerate(evidence_items))
    else:
        cited = [
            (i - 1, evidence_items[i - 1]) for i in cited_indexes if 1 <= i <= len(evidence_items)
        ]
    for position, item in cited:
        db.add(
            AnswerCitation(
                contract_id=contract_id,
                answer_id=answer_id,
                evidence_item_id=item.id,
                answer_span={"marker": position + 1},
            )
        )
    db.flush()
