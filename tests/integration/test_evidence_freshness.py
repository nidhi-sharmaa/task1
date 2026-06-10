"""Integration test: test_evidence_freshness"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models.retrieval import EvidenceItem
from app.services.retrieval.freshness import StaleReason

pytestmark = pytest.mark.integration

DOC_V1 = "# Freshness v1\n\nFreshness marker FRESH-001."
DOC_V2 = "# Freshness v2\n\nUpdated FRESH-002."


def test_evidence_freshness(create_contract, upload_and_ingest, client, db):
    contract = create_contract(name="Freshness Contract")

    upload_and_ingest(
        contract_id=contract.id,
        filename="fresh.md",
        content=DOC_V1,
        external_id="fresh-doc",
    )

    answer = client.post(
        "/api/v1/retrieval/answer",
        headers={"X-Contract-Id": str(contract.id)},
        json={"query": "FRESH-001"},
    )
    assert answer.status_code == 200
    evidence_ids = [uuid.UUID(e) for e in answer.json()["evidence_ids"]]
    assert evidence_ids

    upload_and_ingest(
        contract_id=contract.id,
        filename="fresh.md",
        content=DOC_V2,
        external_id="fresh-doc",
    )

    for eid in evidence_ids:
        item = db.get(EvidenceItem, eid)
        assert item is not None
        assert item.is_stale is True
        assert item.stale_reason == StaleReason.SUPERSEDED.value

    new_answer = client.post(
        "/api/v1/retrieval/answer",
        headers={"X-Contract-Id": str(contract.id)},
        json={"query": "FRESH-002 updated"},
    )
    assert new_answer.status_code == 200
    new_ids = {uuid.UUID(e) for e in new_answer.json()["evidence_ids"]}
    assert not (new_ids & set(evidence_ids))

    stale_in_new = db.scalars(
        select(EvidenceItem).where(
            EvidenceItem.id.in_(new_ids),
            EvidenceItem.is_stale.is_(True),
        )
    ).all()
    assert not stale_in_new
