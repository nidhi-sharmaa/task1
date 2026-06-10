"""Application settings, loaded from environment / .env.

Only DB-relevant settings are required by the database layer, but the full set
is declared here so the same Settings object can grow with the app. Unknown
env vars are ignored so the shared .env file does not break startup.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- App ---
    app_name: str = "snap"
    app_env: str = "local"
    app_debug: bool = True

    # --- PostgreSQL ---
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "snap"
    postgres_password: str = "snap"
    postgres_db: str = "snap"
    # Optional explicit override; when set it wins over the assembled URL.
    database_url: str | None = None

    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 30
    db_echo: bool = False

    # Default text-search configuration used by generated tsvector columns.
    fts_config: str = "english"

    # --- Redis (cache, locks, idempotency keys, embedding staging) ---
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_url: str | None = None
    idempotency_key_ttl_seconds: int = 86400
    # How long computed embeddings are staged in Redis between the embedding and
    # indexing workers.
    embedding_stage_ttl_seconds: int = 3600

    # --- Celery ---
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"
    celery_task_time_limit: int = 1800
    celery_task_soft_time_limit: int = 1500

    # --- Qdrant ---
    qdrant_host: str = "localhost"
    qdrant_http_port: int = 6333
    qdrant_grpc_port: int = 6334
    qdrant_api_key: str | None = None
    qdrant_prefer_grpc: bool = False
    # collection_per_contract | shared_with_payload_filter
    qdrant_isolation_strategy: str = "collection_per_contract"
    qdrant_collection_prefix: str = "contract_"
    qdrant_distance: str = "Cosine"

    # --- Object storage (MinIO / S3 / local) ---
    object_storage_provider: str = "minio"
    object_storage_endpoint: str = "http://localhost:9000"
    object_storage_region: str = "us-east-1"
    object_storage_access_key: str = "snap"
    object_storage_secret_key: str = "snapsecret"
    object_storage_bucket: str = "snap-documents"
    object_storage_use_ssl: bool = False

    # --- Ollama (embeddings + generation) ---
    ollama_base_url: str = "http://localhost:11434"
    ollama_embedding_model: str = "nomic-embed-text"
    ollama_generation_model: str = "llama3.1:8b"
    ollama_request_timeout: int = 120
    embedding_dim: int = 768

    # --- Retrieval (hybrid: FTS + vector) ---
    retrieval_top_k: int = 8          # candidates pulled from each source
    retrieval_min_score: float = 0.2  # vector similarity floor
    retrieval_min_fused_score: float = 0.05  # minimum RRF score to count as evidence
    retrieval_max_evidence: int = 12  # evidence_items persisted per answer
    rrf_k: int = 60                   # Reciprocal Rank Fusion constant
    fts_weight: float = 0.5           # fusion weight for FTS rank
    vector_weight: float = 0.5        # fusion weight for vector rank
    context_max_chars: int = 12000    # cap on assembled context size

    # --- Chunking ---
    chunk_target_tokens: int = 512
    chunk_overlap_tokens: int = 64
    # Markdown shorter than this (post-conversion) triggers the OCR fallback.
    ocr_min_chars_threshold: int = 32

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sqlalchemy_database_uri(self) -> str:
        """SQLAlchemy/psycopg3 connection string (sync driver)."""
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def redis_dsn(self) -> str:
        if self.redis_url:
            return self.redis_url
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def qdrant_url(self) -> str:
        return f"http://{self.qdrant_host}:{self.qdrant_http_port}"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
