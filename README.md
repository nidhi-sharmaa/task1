# SNAP

**Contract-scoped AI Knowledge Operations Platform.**

SNAP ingests documents, grounds answers in retrieved evidence, and supports
template-driven drafting with human review — all under a hard *contract*
tenancy boundary. Every entity, vector, blob, and LLM call belongs to exactly
one contract.

> **Status:** MVP with idempotent ingestion, hybrid retrieval, evidence ledger,
> and contract isolation. See [`docs/ROADMAP.md`](docs/ROADMAP.md) for upcoming work.

## Design Goals
1. **Contract Isolation** — strict per-contract data, vector, and storage separation.
2. **Ingestion Idempotency** — content-addressed versions; safe retries and re-syncs.
3. **Evidence-based Retrieval** — answers bind to citable evidence or are flagged ungrounded.
4. **Future GraphRAG** — structure-first parsing with a pluggable retrieval strategy.

## Idempotency, Retries, Updates, and Deletes

### Idempotency
- **Sources** are unique per `(contract_id, source_type, canonical_uri)`.
- **Documents** are unique per `(contract_id, source_id, source_item_id)` with a normalized `canonical_uri`.
- **Versions** are unique per `(document_id, content_hash)`; identical re-uploads return `completed_no_change` without reprocessing.
- **Element IDs** and **chunk IDs** are deterministic hashes — reprocessing the same version yields identical IDs.
- **Qdrant point IDs** equal chunk IDs; upserts overwrite rather than duplicate.

### Retries
- Per-document Redis locks serialize concurrent uploads of the same logical item.
- Chunk inserts use `ON CONFLICT DO NOTHING` on `(document_version_id, chunk_hash)`.
- Embedding skips chunks that already have `INDEXED` vectors.
- Celery autoretry on embed/index tasks; failed versions remain recoverable without corrupting prior state.
- Every ingestion state transition is logged in `ingestion_run_events` with validated transitions.

### Updates (content changes)
- New content creates a new `document_version` (content hash differs).
- On finalize, the previous current version is **superseded**: chunks and vectors flagged stale, Qdrant points purged.
- Historical evidence remains in the ledger but is marked **stale** and excluded from new answers.

### Deletes
- Documents are soft-deleted (`deleted_at`); chunks/vectors flagged stale; Qdrant points purged.
- Evidence citing deleted documents is marked stale with `stale_reason=deleted`.

### Evidence Freshness
- Each `evidence_item` records `freshness_at`, `is_stale`, and `stale_reason`.
- Superseded, deleted, or unauthorized chunks cannot appear in new retrieval results.
- Answers without sufficient retrieval evidence return `insufficient_evidence` diagnostics — no fabricated citations.

### Validation Gates
- **Parser validation** quarantines runs when artifacts are missing, chunks are empty/duplicate, or element mapping fails.
- **Pre-index gate** ensures versions are chunked before embedding.
- **Post-index gate** verifies all live chunks have indexed vectors before finalize.
- **Qdrant contract guard** raises `SecurityError` if `contract_id` is missing on search/upsert/delete.

## Tech Stack
FastAPI · PostgreSQL · SQLAlchemy · Alembic · Redis · Celery · Qdrant ·
MinIO (object storage) · Ollama (LLM) · Docker.

## Architecture at a Glance
- **Application plane:** FastAPI API, Celery workers, Celery beat.
- **Data plane:** PostgreSQL (system of record), Redis (broker/cache/locks),
  Qdrant (vectors), MinIO (blobs).
- **Model plane:** Ollama (embeddings + generation).

Full details:
- [`docs/TEAM_GUIDE.md`](docs/TEAM_GUIDE.md) — **start here**: run locally, API walkthrough, team talking points.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — overview + diagrams.
- [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) — entities & scoping rules.
- [`docs/SERVICE_BOUNDARIES.md`](docs/SERVICE_BOUNDARIES.md) — bounded contexts.
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — phased delivery plan.

## Repository Layout
```
SNAP/
├── app/
│   ├── api/            # FastAPI app + versioned routers + deps (auth, scope)
│   ├── core/           # settings, security, logging, tenancy context
│   ├── db/             # engine, session, declarative Base
│   ├── models/         # SQLAlchemy models (all contract-scoped)
│   ├── schemas/        # Pydantic API contracts
│   ├── repositories/   # contract-filtered data access
│   ├── services/       # bounded contexts (tenancy, ingestion, parsing,
│   │                   #   embedding, retrieval, generation, drafting, audit)
│   ├── workers/        # Celery app + tasks
│   ├── integrations/   # postgres, redis, qdrant, ollama, object_storage clients
│   └── main.py         # ASGI entrypoint
├── alembic/            # migrations (versions/)
├── docker/             # api/worker Dockerfiles + entrypoints
├── docs/               # architecture documentation
├── scripts/            # operational scripts
├── tests/              # unit + integration
├── docker-compose.yml
├── pyproject.toml
├── alembic.ini
└── .env.example
```

## Quick Start (local)
```bash
cp .env.example .env          # then edit secrets
docker compose up -d          # api, worker, beat, postgres, redis, qdrant, minio, ollama

# Pull the models Ollama will use (first run only):
docker compose exec ollama ollama pull nomic-embed-text
docker compose exec ollama ollama pull llama3.1:8b

# Optional Celery monitoring UI (Flower):
docker compose --profile tools up -d flower
```

Default local endpoints:

| Service | URL |
|---------|-----|
| API | http://localhost:8000 |
| MinIO console | http://localhost:9001 |
| Qdrant | http://localhost:6333 |
| Ollama | http://localhost:11434 |
| Flower (profile `tools`) | http://localhost:5555 |

## Testing
```bash
# Unit tests (no external services)
pytest tests/unit -v

# Integration tests (requires docker compose stack)
pytest tests/integration -m integration -v
```

## Configuration
All configuration is environment-driven. Start from
[`.env.example`](.env.example); every variable is documented inline.

## Conventions
- Every domain entity carries `contract_id`, `created_at`, `updated_at`.
- Repository queries are always contract-filtered (`ENFORCE_CONTRACT_SCOPE`).
- The API container is the sole owner of Alembic migrations; workers never migrate.
- PostgreSQL is the source of truth; Qdrant and MinIO are rebuildable.
