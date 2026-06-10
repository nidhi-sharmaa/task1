"""End-to-end contract isolation tests."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.chunk import Chunk
from app.models.retrieval import AnswerCitation, EvidenceItem
from tests.helpers.support import assert_no_cross_contract

pytestmark = pytest.mark.integration

DOC_A = (
    "# Contract A Policy\n\n"
    "Contract A governs renewable energy procurement. "
    "The secret keyword is ALPHA-111 for audit verification."
)
DOC_B = (
    "# Contract B Policy\n\n"
    "Contract B governs maritime shipping regulations. "
    "The secret keyword is BETA-222 for audit verification."
)


def test_contract_isolation_end_to_end(
    create_contract,
    upload_and_ingest,
    client,
    db,
):
    contract_a = create_contract(name="Contract A")
    contract_b = create_contract(name="Contract B")

    upload_and_ingest(
        contract_id=contract_a.id,
        filename="policy-a.md",
        content=DOC_A,
        external_id="policy-a",
    )
    upload_and_ingest(
        contract_id=contract_b.id,
        filename="policy-b.md",
        content=DOC_B,
        external_id="policy-b",
    )

    fts_calls: list[uuid.UUID] = []
    vector_calls: list[uuid.UUID] = []

    original_fts = __import__(
        "app.services.retrieval.fts", fromlist=["fts_search"]
    ).fts_search
    original_vector = __import__(
        "app.services.retrieval.qdrant_search", fromlist=["vector_search"]
    ).vector_search

    def tracked_fts(db_session, *, contract_id, query, limit):
        fts_calls.append(contract_id)
        assert contract_id == contract_a.id, (
            f"FTS invoked for wrong contract: {contract_id}, expected {contract_a.id}"
        )
        return original_fts(db_session, contract_id=contract_id, query=query, limit=limit)

    def tracked_vector(*, contract_id, query, limit, score_threshold=None):
        vector_calls.append(contract_id)
        assert contract_id == contract_a.id, (
            f"Vector search invoked for wrong contract: {contract_id}, expected {contract_a.id}"
        )
        return original_vector(
            contract_id=contract_id,
            query=query,
            limit=limit,
            score_threshold=score_threshold,
        )

    query = "renewable energy ALPHA-111"
    with patch("app.services.retrieval.service.fts_mod.fts_search", side_effect=tracked_fts):
        with patch(
            "app.services.retrieval.service.qdrant_search.vector_search",
            side_effect=tracked_vector,
        ):
            response = client.post(
                "/api/v1/retrieval/answer",
                headers={"X-Contract-Id": str(contract_a.id)},
                json={"query": query},
            )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_grounded"] is True

    # Ledger read-back: citations + evidence must stay in Contract A.
    ledger = client.get(
        f"/api/v1/retrieval/answers/{body['answer_id']}",
        headers={"X-Contract-Id": str(contract_a.id)},
    )
    assert ledger.status_code == 200
    ledger_body = ledger.json()

    evidence_ids = [uuid.UUID(e["id"]) for e in ledger_body["evidence"]]
    citation_ids = [uuid.UUID(c["id"]) for c in ledger_body["citations"]]
    chunk_ids = [
        uuid.UUID(e["chunk_id"]) for e in ledger_body["evidence"] if e["chunk_id"]
    ]

    assert chunk_ids, "expected retrieved chunks for Contract A query"
    assert fts_calls, "FTS path must run with contract_id filtering"
    assert vector_calls, "Vector path must run with contract_id filtering"
    assert all(cid == contract_a.id for cid in fts_calls)
    assert all(cid == contract_a.id for cid in vector_calls)

    assert_no_cross_contract(
        db,
        expected_contract_id=contract_a.id,
        forbidden_contract_id=contract_b.id,
        chunk_ids=chunk_ids,
        evidence_ids=evidence_ids,
        citation_ids=citation_ids,
    )

    # Every retrieved chunk must belong to Contract A documents only.
    contract_b_chunk_ids = set(
        db.scalars(select(Chunk.id).where(Chunk.contract_id == contract_b.id)).all()
    )
    leaked = set(chunk_ids) & contract_b_chunk_ids
    assert not leaked, f"CROSS-CONTRACT LEAK: chunks from Contract B retrieved: {leaked}"

    # Trace must record hybrid retrieval under the scoped contract query.
    trace = body["trace"]
    assert trace["query"] == query
    assert trace["strategy"] == "hybrid_rrf"
    assert trace["counts"]["merged"] >= 1

    # No evidence rows may reference Contract B chunks.
    for evidence_id in evidence_ids:
        item = db.get(EvidenceItem, evidence_id)
        assert item is not None
        if item.chunk_id:
            chunk = db.get(Chunk, item.chunk_id)
            assert chunk is not None
            assert chunk.contract_id == contract_a.id

    for citation_id in citation_ids:
        citation = db.get(AnswerCitation, citation_id)
        assert citation.contract_id == contract_a.id
        evidence = db.get(EvidenceItem, citation.evidence_item_id)
        assert evidence.contract_id == contract_a.id
