"""Integration test: test_unauthorized_access"""

from __future__ import annotations

import uuid

import pytest

pytestmark = pytest.mark.integration

DOC = "# Secret\n\nUnauthorized access marker AUTH-001."


def test_unauthorized_access(create_contract, upload_and_ingest, client):
    contract_a = create_contract(name="Auth Contract A")
    contract_b = create_contract(name="Auth Contract B")

    upload_and_ingest(
        contract_id=contract_a.id,
        filename="secret.md",
        content=DOC,
        external_id="secret",
    )

    missing_contract = client.post(
        "/api/v1/retrieval/search",
        headers={"X-Contract-Id": str(uuid.uuid4())},
        json={"query": "AUTH-001"},
    )
    assert missing_contract.status_code == 404

    no_header = client.post(
        "/api/v1/retrieval/search",
        json={"query": "AUTH-001"},
    )
    assert no_header.status_code == 422

    wrong_contract_delete = client.delete(
        f"/api/v1/ingestion/documents/{uuid.uuid4()}",
        headers={"X-Contract-Id": str(contract_b.id)},
    )
    assert wrong_contract_delete.status_code == 404
