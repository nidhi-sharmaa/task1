"""End-to-end test: test_no_evidence_no_answer"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

DOC = "# Evidence Doc\n\nMarker EVIDENCE-ONLY-001."


def test_no_evidence_no_answer(create_contract, upload_and_ingest, client):
    contract = create_contract(name="No Evidence Contract")
    uploaded = upload_and_ingest(
        contract_id=contract.id,
        filename="evidence.md",
        content=DOC,
        external_id="evidence-doc",
    )

    delete_resp = client.delete(
        f"/api/v1/ingestion/documents/{uploaded['document_id']}",
        headers={"X-Contract-Id": str(contract.id)},
    )
    assert delete_resp.status_code == 200

    response = client.post(
        "/api/v1/retrieval/answer",
        headers={"X-Contract-Id": str(contract.id)},
        json={"query": "EVIDENCE-ONLY-001"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["is_grounded"] is False
    assert body["answer_type"] == "insufficient_evidence"
    assert body["evidence_ids"] == []
    assert body["trace"].get("insufficient_evidence") is True
