"""Integration test: test_failed_parse_retry"""

from __future__ import annotations

import uuid

import pytest

from app.models.document import DocumentVersion
from app.models.enums import IngestionState, VersionStatus
from app.services.parsing.service import parse_version
from tests.helpers.pipeline import run_ingestion_pipeline, wait_for_version

pytestmark = pytest.mark.integration

DOC = "# Retry Parse\n\nContent for failed parse retry RETRY-PARSE-001."


def test_failed_parse_retry(create_contract, client, db, monkeypatch):
    contract = create_contract(name="Parse Retry Contract")

    calls = {"n": 0}
    real_parse = parse_version

    def flaky_parse(db_session, version_id):
        calls["n"] += 1
        if calls["n"] == 1:
            version = db_session.get(DocumentVersion, version_id)
            version.status = VersionStatus.FAILED
            version.ingestion_state = IngestionState.FAILED
            version.error = "simulated parse failure"
            db_session.commit()
            raise RuntimeError("simulated parse failure")
        return real_parse(db_session, version_id)

    monkeypatch.setattr("app.workers.tasks.parsing.parse_version", flaky_parse)

    response = client.post(
        "/api/v1/ingestion/upload",
        headers={"X-Contract-Id": str(contract.id)},
        files={"file": ("retry.md", DOC.encode(), "text/plain")},
        data={"external_id": "retry-parse"},
    )
    assert response.status_code == 202
    version_id = uuid.UUID(response.json()["version_id"])

    with pytest.raises(Exception):
        run_ingestion_pipeline(str(version_id))

    db.expire_all()
    version = db.get(DocumentVersion, version_id)
    assert version.status == VersionStatus.FAILED

    monkeypatch.setattr("app.workers.tasks.parsing.parse_version", real_parse)
    run_ingestion_pipeline(str(version_id))
    wait_for_version(db, version_id)

    version = db.get(DocumentVersion, version_id)
    assert version.status == VersionStatus.COMPLETE
    assert version.ingestion_state == IngestionState.COMPLETED
