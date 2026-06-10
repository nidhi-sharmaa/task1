"""Integration test fixtures (requires Docker stack)."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from typing import Any

import httpx
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings

get_settings.cache_clear()

from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.integrations.ollama.client import get_ollama  # noqa: E402
from app.integrations.qdrant.client import get_vector_store  # noqa: E402
from app.main import app  # noqa: E402
from app.models.contract import Contract  # noqa: E402
from app.models.enums import ContractStatus  # noqa: E402
from tests.helpers.pipeline import run_ingestion_pipeline, wait_for_version  # noqa: E402
from tests.helpers.support import mock_convert, mock_ollama_embed, mock_ollama_generate  # noqa: E402


def _service_reachable(url: str) -> bool:
    try:
        resp = httpx.get(url, timeout=2.0)
        return resp.status_code < 500
    except Exception:
        return False


def _postgres_reachable() -> bool:
    settings = get_settings()
    try:
        with psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            user=settings.postgres_user,
            password=settings.postgres_password,
            dbname=settings.postgres_db,
            connect_timeout=2,
        ) as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def integration_stack_ready() -> None:
    settings = get_settings()
    missing: list[str] = []
    if not _postgres_reachable():
        missing.append("postgres")
    try:
        import redis

        redis.Redis.from_url(settings.redis_dsn, socket_connect_timeout=2).ping()
    except Exception:
        missing.append("redis")
    if not _service_reachable(f"{settings.qdrant_url}/readyz"):
        if not _service_reachable(f"{settings.qdrant_url}/collections"):
            missing.append("qdrant")
    if not _service_reachable(f"{settings.object_storage_endpoint}/minio/health/live"):
        missing.append("minio")
    if missing:
        pytest.skip(f"integration services unavailable: {', '.join(missing)}")


@pytest.fixture(scope="session", autouse=True)
def apply_migrations(integration_stack_ready: None) -> None:
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def ensure_object_storage_bucket(integration_stack_ready: None) -> None:
    from app.integrations.object_storage.client import get_object_storage

    get_object_storage.cache_clear()
    get_object_storage().ensure_bucket()


@pytest.fixture(autouse=True)
def reset_db(integration_stack_ready: None) -> Generator[None, None, None]:
    with SessionLocal() as db:
        db.execute(text("SET session_replication_role = 'replica'"))
        for table in reversed(Base.metadata.sorted_tables):
            db.execute(text(f'TRUNCATE TABLE "{table.name}" RESTART IDENTITY CASCADE'))
        db.execute(text("SET session_replication_role = 'origin'"))
        db.commit()
    yield


@pytest.fixture(autouse=True)
def stub_external_intelligence(monkeypatch: pytest.MonkeyPatch) -> None:
    get_settings.cache_clear()
    get_ollama.cache_clear()
    get_vector_store.cache_clear()
    monkeypatch.setattr("app.services.parsing.converter.convert", mock_convert)
    monkeypatch.setattr(
        "app.integrations.ollama.client.OllamaClient.embed",
        lambda self, texts, model=None: mock_ollama_embed(texts, model),
    )
    monkeypatch.setattr(
        "app.integrations.ollama.client.OllamaClient.generate",
        lambda self, prompt, model=None, **opts: mock_ollama_generate(prompt, model, **opts),
    )


@pytest.fixture
def db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def create_contract(db: Session):
    def _create(name: str = "Test Contract") -> Contract:
        contract = Contract(
            name=name,
            slug=f"test-{uuid.uuid4().hex[:12]}",
            status=ContractStatus.ACTIVE,
        )
        db.add(contract)
        db.commit()
        db.refresh(contract)
        return contract

    return _create


@pytest.fixture
def upload_and_ingest(client: TestClient, db: Session):
    def _upload(
        *,
        contract_id: uuid.UUID,
        filename: str,
        content: str,
        external_id: str | None = None,
    ) -> dict[str, Any]:
        response = client.post(
            "/api/v1/ingestion/upload",
            headers={"X-Contract-Id": str(contract_id)},
            files={"file": (filename, content.encode("utf-8"), "text/plain")},
            data={"external_id": external_id or filename},
        )
        assert response.status_code == 202, response.text
        body = response.json()
        if body["queued"]:
            run_ingestion_pipeline(body["version_id"])
            wait_for_version(db, uuid.UUID(body["version_id"]))
        return body

    return _upload
