"""Integration test: test_changed_upload_versioning"""

from __future__ import annotations

import pytest

from tests.helpers.support import entity_counts

pytestmark = pytest.mark.integration

DOC_V1 = "# Policy v1\n\nBaseline ALPHA keyword."
DOC_V2 = "# Policy v2\n\nUpdated GAMMA keyword revision."


def test_changed_upload_versioning(create_contract, upload_and_ingest, db):
    contract = create_contract(name="Versioning Contract")
    upload_and_ingest(
        contract_id=contract.id,
        filename="policy.md",
        content=DOC_V1,
        external_id="policy",
    )
    baseline = entity_counts(db, contract_id=contract.id)

    upload_and_ingest(
        contract_id=contract.id,
        filename="policy.md",
        content=DOC_V2,
        external_id="policy",
    )
    after = entity_counts(db, contract_id=contract.id)
    assert after["documents"] == baseline["documents"]
    assert after["versions"] == baseline["versions"] + 1
    assert after["chunks"] > baseline["chunks"]
