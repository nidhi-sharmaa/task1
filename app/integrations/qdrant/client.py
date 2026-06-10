"""Qdrant vector store client with per-contract isolation and security guards."""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Sequence

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import SecurityError

logger = get_logger(__name__)

if TYPE_CHECKING:
    from qdrant_client.http import models as qmodels

_SHARED_COLLECTION = "snap_shared"


def deterministic_point_id(contract_id: uuid.UUID, chunk_id: uuid.UUID) -> str:
    """Qdrant point ID equals chunk_id per contract-scoped evidence spec."""
    _ = contract_id  # contract isolation enforced at collection/filter layer
    return str(chunk_id)


def _models():
    from qdrant_client.http import models as qmodels

    return qmodels


class VectorStore:
    def __init__(self) -> None:
        from qdrant_client import QdrantClient

        qmodels = _models()
        self._client = QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
            prefer_grpc=settings.qdrant_prefer_grpc,
        )
        self._strategy = settings.qdrant_isolation_strategy
        self._distance = getattr(
            qmodels.Distance, settings.qdrant_distance.upper(), qmodels.Distance.COSINE
        )

    def collection_name(self, contract_id: uuid.UUID) -> str:
        if self._strategy == "shared_with_payload_filter":
            return _SHARED_COLLECTION
        return f"{settings.qdrant_collection_prefix}{contract_id}"

    def ensure_collection(self, contract_id: uuid.UUID, dim: int) -> str:
        qmodels = _models()
        name = self.collection_name(contract_id)
        if not self._client.collection_exists(name):
            self._client.create_collection(
                collection_name=name,
                vectors_config=qmodels.VectorParams(size=dim, distance=self._distance),
            )
            if self._strategy == "shared_with_payload_filter":
                self._client.create_payload_index(
                    collection_name=name,
                    field_name="contract_id",
                    field_schema=qmodels.PayloadSchemaType.KEYWORD,
                )
        return name

    def upsert(
        self,
        contract_id: uuid.UUID | None,
        points: Sequence[tuple[str, list[float], dict[str, Any]]],
    ) -> None:
        if contract_id is None:
            logger.error("security.qdrant_missing_contract_filter operation=upsert")
            raise SecurityError("contract_id is required for Qdrant upsert")
        qmodels = _models()
        name = self.collection_name(contract_id)
        self._client.upsert(
            collection_name=name,
            points=[
                qmodels.PointStruct(
                    id=pid, vector=vector, payload={**payload, "contract_id": str(contract_id)}
                )
                for pid, vector, payload in points
            ],
        )

    def delete_points(self, contract_id: uuid.UUID | None, point_ids: Sequence[str]) -> None:
        if not point_ids:
            return
        if contract_id is None:
            logger.error("security.qdrant_missing_contract_filter operation=delete")
            raise SecurityError("contract_id is required for Qdrant delete")
        qmodels = _models()
        name = self.collection_name(contract_id)
        self._client.delete(
            collection_name=name,
            points_selector=qmodels.PointIdsList(points=list(point_ids)),
        )

    def count_points(self, contract_id: uuid.UUID) -> int:
        name = self.collection_name(contract_id)
        if not self._client.collection_exists(name):
            return 0
        return self._client.count(collection_name=name, exact=True).count

    def search(
        self,
        contract_id: uuid.UUID | None,
        vector: list[float],
        limit: int,
        score_threshold: float | None = None,
    ) -> list["qmodels.ScoredPoint"]:
        if contract_id is None:
            logger.error("security.qdrant_missing_contract_filter operation=search")
            raise SecurityError("contract_id filter is required for Qdrant search")
        qmodels = _models()
        name = self.collection_name(contract_id)
        query_filter = None
        if self._strategy == "shared_with_payload_filter":
            query_filter = qmodels.Filter(
                must=[
                    qmodels.FieldCondition(
                        key="contract_id", match=qmodels.MatchValue(value=str(contract_id))
                    )
                ]
            )
        response = self._client.query_points(
            collection_name=name,
            query=vector,
            limit=limit,
            score_threshold=score_threshold,
            query_filter=query_filter,
        )
        return list(response.points)


@lru_cache
def get_vector_store() -> VectorStore:
    return VectorStore()
