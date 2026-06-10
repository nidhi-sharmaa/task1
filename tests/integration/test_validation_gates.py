"""Integration test: test_validation_gates"""

from __future__ import annotations

import uuid

import pytest

from app.services.validation.gates import run_validation_gates

pytestmark = pytest.mark.integration

DOC = "# Validation Gates\n\nGate validation marker GATE-001."


def test_validation_gates(create_contract, upload_and_ingest, db):
    contract = create_contract(name="Validation Gates Contract")
    body = upload_and_ingest(
        contract_id=contract.id,
        filename="gates.md",
        content=DOC,
        external_id="gates-doc",
    )
    version_id = uuid.UUID(body["version_id"])

    result = run_validation_gates(db, version_id)
    assert result.passed, result.errors
    assert len(result.gates) == 8
    for name, gate in result.gates.items():
        assert gate.passed, f"gate {name} failed: {gate.errors}"
