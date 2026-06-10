# SNAP — Team Guide: What It Is, How to Run It, What It Does

**SNAP** is a **contract-scoped AI Knowledge Operations Platform**. Every document, chunk, vector, and answer belongs to exactly one **contract** (tenant). Contracts cannot see each other's data.

The MVP covers: **document ingestion**, **hybrid search**, **evidence-backed Q&A**, **contract isolation**, **validation gates**, and **failure recovery** — verified by a **42-test suite** (20 unit + 22 integration).

---

## Table of Contents

1. [What Problem It Solves](#1-what-problem-it-solves)
2. [Architecture](#2-architecture)
3. [How to Run It (Local, Full Stack)](#3-how-to-run-it-local-full-stack)
4. [All API Endpoints (MVP)](#4-all-api-endpoints-mvp)
5. [Feature Deep-Dives](#5-feature-deep-dives)
6. [Test Suite & Quality Gates](#6-test-suite--quality-gates)
7. [Optional Tooling](#7-optional-tooling)
8. [What's Built vs. Planned](#8-whats-built-vs-planned)
9. [Explaining SNAP to Different Audiences](#9-explaining-snap-to-different-audiences)
10. [Troubleshooting](#10-troubleshooting)
11. [Quick Reference](#11-quick-reference)

---

## 1. What Problem It Solves

| Problem | How SNAP handles it |
|---------|---------------------|
| "Our AI answers from the wrong client's docs" | Every API call requires `X-Contract-Id`; DB, Qdrant, and storage are all contract-filtered; cross-contract access returns 404 |
| "We uploaded the same file twice and got duplicates" | Content-hash idempotency — identical uploads are no-ops at every layer (DB + Qdrant) |
| "We can't prove where an answer came from" | Evidence ledger: every answer stores citations, scores, freshness, and a full retrieval trace |
| "Document changed but old answers still cite old content" | Version supersession marks old chunks/vectors/evidence as stale with `stale_reason=superseded` |
| "The AI made up an answer with no supporting docs" | Answers without retrieval evidence return `answer_type: insufficient_evidence` — no fabricated citations |
| "Ingestion failed halfway and corrupted our data" | State machine + validation gates + safe retry; failed versions recover without duplicating entities |
| "We deleted a doc but it still shows up in search" | Soft-delete stales all artifacts, purges Qdrant, and blocks retrieval |

---

## 2. Architecture

```mermaid
flowchart LR
    Client[API Client] -->|X-Contract-Id| API[FastAPI API :8000]

    API --> PG[(PostgreSQL)]
    API --> Redis[(Redis)]
    API --> Qdrant[(Qdrant)]
    API --> Ollama[Ollama LLM]

    API -->|enqueue| Redis
    Redis --> Workers[Celery Workers]

    Workers --> PG
    Workers --> MinIO[MinIO Storage]
    Workers --> Qdrant
    Workers --> Ollama
```

### Three Planes

| Plane | Components | Role |
|-------|------------|------|
| **Application** | FastAPI API, 4 Celery workers, beat scheduler | Request handling + async pipelines |
| **Data** | PostgreSQL, Redis, Qdrant, MinIO | System of record, queue/locks, vectors, files |
| **Model** | Ollama | Embeddings + text generation |

### Ingestion Pipeline Flow

```
Upload → Queue → Parse → Normalize → Chunk → Embed → Index → Validate → Complete
```

Four dedicated workers consume separate Celery queues so each stage scales independently:

| Worker | Queue | Responsibility |
|--------|-------|----------------|
| `ingestion_worker` | `ingestion` | Orchestration, finalize, supersede |
| `parser_worker` | `parsing` | Convert → normalize → elements → chunks |
| `embedding_worker` | `embedding` | Ollama batch embeddings |
| `indexing_worker` | `indexing` | Qdrant upsert, vector purge |

Companion docs:

- [`ARCHITECTURE.md`](./ARCHITECTURE.md) — detailed design + diagrams
- [`DATA_MODEL.md`](./DATA_MODEL.md) — entities & scoping rules
- [`SERVICE_BOUNDARIES.md`](./SERVICE_BOUNDARIES.md) — bounded contexts
- [`ROADMAP.md`](./ROADMAP.md) — phased delivery plan

---

## 3. How to Run It (Local, Full Stack)

### Prerequisites

- Docker + Docker Compose
- ~8 GB RAM (Ollama models are the heavy part)
- Ports free: `8000`, `5432`, `6379`, `6333`, `9000`, `9001`, `11434`

### Step 1 — Configure Environment

```bash
cd SNAP
cp .env.example .env
```

The defaults in `.env.example` work for Docker Compose as-is.

### Step 2 — Start Everything

```bash
docker compose up -d --build
```

This starts:

| Service | Purpose | Port |
|---------|---------|------|
| `api` | REST API + auto-migrations | **8000** |
| `ingestion_worker` | Pipeline orchestration | — |
| `parser_worker` | PDF/DOCX → markdown → chunks | — |
| `embedding_worker` | Ollama embeddings | — |
| `indexing_worker` | Qdrant vector upsert | — |
| `beat` | Scheduled jobs (future sync) | — |
| `postgres` | Database | 5432 |
| `redis` | Celery broker + locks | 6379 |
| `qdrant` | Vector search | 6333 |
| `minio` | File storage (S3-compatible) | 9000 / **9001** (console) |
| `ollama` | LLM runtime | 11434 |

### Step 3 — Pull Ollama Models (First Time Only)

```bash
docker compose exec ollama ollama pull nomic-embed-text
docker compose exec ollama ollama pull llama3.1:8b
```

Without these, embedding and answer generation will fail.

### Step 4 — Verify Health

```bash
curl http://localhost:8000/health    # {"status":"ok"}
curl http://localhost:8000/ready     # {"status":"ready"}
```

Open the interactive API explorer: **http://localhost:8000/docs**

### Step 5 — Create a Contract (Required Before Any API Call)

There is no contract-creation API yet. Seed one directly in Postgres:

```bash
docker compose exec postgres psql -U snap -d snap -c "
INSERT INTO contracts (id, name, slug, status, settings, created_at, updated_at)
VALUES (
  gen_random_uuid(),
  'Demo Contract',
  'demo-' || substr(md5(random()::text), 1, 8),
  'active',
  '{}',
  now(),
  now()
)
RETURNING id, name, slug;
"
```

Copy the returned `id` — you'll use it as `X-Contract-Id` on every request.

### Step 6 — End-to-End Demo

Replace `YOUR_CONTRACT_ID` below.

**Upload a document:**

```bash
curl -X POST http://localhost:8000/api/v1/ingestion/upload \
  -H "X-Contract-Id: YOUR_CONTRACT_ID" \
  -F "file=@/path/to/your-document.pdf" \
  -F "external_id=my-policy-doc"
```

Response includes `version_id` and `queued: true`. Workers process it asynchronously.

**Poll ingestion status:**

```bash
curl http://localhost:8000/api/v1/ingestion/versions/VERSION_ID \
  -H "X-Contract-Id: YOUR_CONTRACT_ID"
```

Wait until `"status": "complete"`.

**Search (no LLM):**

```bash
curl -X POST http://localhost:8000/api/v1/retrieval/search \
  -H "X-Contract-Id: YOUR_CONTRACT_ID" \
  -H "Content-Type: application/json" \
  -d '{"query": "What is the refund policy?"}'
```

**Ask a question (retrieval + LLM + evidence ledger):**

```bash
curl -X POST http://localhost:8000/api/v1/retrieval/answer \
  -H "X-Contract-Id: YOUR_CONTRACT_ID" \
  -H "Content-Type: application/json" \
  -d '{"query": "What is the refund policy?"}'
```

A grounded answer includes `is_grounded: true` and `answer_type: "grounded"`. When no evidence is found:

```json
{
  "is_grounded": false,
  "answer_type": "insufficient_evidence",
  "evidence_ids": [],
  "trace": { "insufficient_evidence": true }
}
```

**Read the evidence ledger for an answer:**

```bash
curl http://localhost:8000/api/v1/retrieval/answers/ANSWER_ID \
  -H "X-Contract-Id: YOUR_CONTRACT_ID"
```

**Delete a document:**

```bash
curl -X DELETE http://localhost:8000/api/v1/ingestion/documents/DOCUMENT_ID \
  -H "X-Contract-Id: YOUR_CONTRACT_ID"
```

---

## 4. All API Endpoints (MVP)

| Method | Path | What it does |
|--------|------|--------------|
| `GET` | `/health` | Liveness check |
| `GET` | `/ready` | Readiness check |
| `POST` | `/api/v1/ingestion/upload` | Upload a document → queue ingestion pipeline |
| `GET` | `/api/v1/ingestion/versions/{id}` | Poll version status |
| `DELETE` | `/api/v1/ingestion/documents/{id}` | Soft-delete document, purge vectors, stale evidence |
| `POST` | `/api/v1/retrieval/search` | Hybrid search — ranked chunks + context, no LLM |
| `POST` | `/api/v1/retrieval/answer` | Hybrid search → Ollama answer → persist evidence ledger |
| `GET` | `/api/v1/retrieval/answers/{id}` | Read answer with citations, evidence, retrieval trace |

### Version Status Lifecycle

```
pending → parsing → chunked → embedding → indexing → complete
                                                      ↘ failed
                                                      ↘ superseded (previous version)
```

When content changes, the previous version becomes `superseded`.

### Access Control (Current MVP)

| Scenario | HTTP status |
|----------|-------------|
| Missing `X-Contract-Id` header | `422` |
| Unknown contract ID | `404` |
| Cross-contract document access (delete, read) | `404` |

**Note:** JWT / user auth is not wired yet — contract scope is validated, but there is no login flow.

---

## 5. Feature Deep-Dives

### 5.1 Document Ingestion

**Supported formats:** PDF, DOCX, PPTX, XLSX

**Conversion chain:** MarkItDown → Unstructured fallback → OCR fallback → Markdown → Normalized JSON → Document Elements → Chunks

**Stored in MinIO (per version):**

| Artifact | Description |
|----------|-------------|
| Original file | Raw upload |
| Markdown | Converted text |
| Normalized JSON | Structured blocks (headings, paragraphs, lists, etc.) |

**Idempotency guarantees:**

| Layer | Mechanism |
|-------|-----------|
| Document | Unique on `(contract_id, source_id, source_item_id)` with normalized canonical URI |
| Version | Unique on content hash per document |
| Element | Deterministic `element_id()` hash |
| Chunk | Unique on `(document_version_id, chunk_hash)` + deterministic `chunk_id()` |
| Vector | Qdrant point ID equals chunk ID; upserts overwrite rather than duplicate |

**Content change flow:**

1. New `document_version` created (different content hash)
2. Pipeline runs for the new version
3. On finalize: previous version marked `superseded`
4. Old chunks flagged `is_stale`, old vectors purged from Qdrant
5. Evidence citing the old version marked `is_stale` with `stale_reason=superseded`

**Failure recovery:**

- Parse failures mark the version `failed`; retry with the same content re-processes safely
- Qdrant / FTS partial failures raise `IndexingError`; retry completes without duplicate vectors
- Re-ingesting an already-complete version is a no-op (`completed_no_change`)
- Every state transition is logged in `ingestion_run_events` via a validated state machine

### 5.2 Validation Gates

After ingestion completes, eight validation gates run (fail-closed):

| Gate | Checks |
|------|--------|
| `contract_boundary` | Version belongs to an active contract |
| `artifact_completeness` | Original, markdown, and normalized artifacts exist in object storage |
| `chunk_integrity` | Non-empty, non-duplicate chunks for the version |
| `fts_integrity` | PostgreSQL `tsvector` columns populated |
| `vector_integrity` | Every live chunk has an `INDEXED` vector in Qdrant |
| `version_integrity` | Version status and ingestion state are consistent |
| `retrieval_isolation` | All chunks belong to the version's contract |
| `evidence_freshness` | No stale chunks on a new version |

Parser validation quarantines runs when artifacts are missing or chunk/element mapping fails.

### 5.3 Hybrid Retrieval

Every search runs **both**:

1. **PostgreSQL full-text search** — `ts_rank` over chunk `tsvector` columns
2. **Qdrant semantic search** — Ollama query embedding vs. indexed chunk vectors

Results are merged with **Reciprocal Rank Fusion (RRF)**, reranked, and assembled into a citation-numbered context block (`[1]`, `[2]`, …).

**Contract isolation** is enforced at three layers:

1. PostgreSQL `WHERE contract_id = ?` on every query
2. Qdrant per-contract collections (or mandatory payload filter)
3. Post-merge chunk re-fetch under contract filter (defense in depth)
4. Qdrant contract guard raises `SecurityError` if `contract_id` is missing on search/upsert/delete

### 5.4 Evidence Ledger

Every `/answer` call persists:

| Entity | What it stores |
|--------|----------------|
| `prompt_run` | Query, model, latency, full retrieval trace (timings, counts, strategy) |
| `evidence_items` | Source document, chunk, page, section, FTS score, vector score, confidence, freshness |
| `answer` | Generated text, grounded flag, `answer_type`, confidence |
| `answer_citations` | Links answer spans to evidence items |

**Evidence freshness:**

| Field | Purpose |
|-------|---------|
| `freshness_at` | When the cited version was ingested |
| `is_stale` | Whether this evidence is still valid for new answers |
| `stale_reason` | Why it was invalidated: `superseded`, `deleted`, `chunk_stale`, `unauthorized` |

Historical evidence is preserved for audit even when stale. Stale evidence is excluded from new retrieval and answers.

### 5.5 Document Delete

Soft-delete flow:

1. `documents.deleted_at` set
2. All chunks for all versions marked `is_stale`
3. All vectors marked `STALE` and purged from Qdrant
4. All evidence citing the document marked `is_stale` with `stale_reason=deleted`
5. Retrieval returns nothing from the deleted document
6. Answers return `insufficient_evidence` — no fabricated citations

Postgres rows are retained for audit.

---

## 6. Test Suite & Quality Gates

SNAP has **42 automated tests** — **20 unit** (no external services) and **22 integration** (requires Docker stack). All must pass for MVP acceptance.

### Running Tests

```bash
# Unit tests only — fast, no Docker required
pytest tests/unit -v

# Integration tests — requires postgres, redis, qdrant, minio
./scripts/run_integration_tests.sh

# Full suite
pytest tests/ -v
```

Manual integration run:

```bash
docker compose up -d postgres redis qdrant minio
POSTGRES_HOST=localhost REDIS_HOST=localhost QDRANT_HOST=localhost \
  OBJECT_STORAGE_ENDPOINT=http://localhost:9000 \
  python3 -m pytest tests/integration -m integration -v
```

### Integration Tests (22) — End-to-End Against Real Services

#### Core MVP Gate (original three)

| Test | File | What it validates |
|------|------|-------------------|
| `test_contract_isolation_end_to_end` | `test_contract_isolation.py` | Two contracts; retrieval in Contract A never leaks Contract B chunks, evidence, or citations; FTS and vector paths scoped to contract |
| `test_ingestion_idempotency` | `test_ingestion_idempotency.py` | Duplicate upload is no-op; modified upload supersedes v1, stales artifacts; search returns only latest version |
| `test_document_delete_cleanup` | `test_document_delete_cleanup.py` | Delete stales chunks/vectors/evidence, purges Qdrant, blocks search and answer |

#### Full Platform Acceptance

| Test | File | What it validates |
|------|------|-------------------|
| `test_e2e_evidence_platform_acceptance` | `test_e2e_acceptance.py` | **Master acceptance test** — idempotency, versioning, evidence staleness, cross-contract isolation, delete cleanup, no-evidence answers, no duplicate chunks/vectors |

#### Idempotency & Versioning (extended)

| Test | File | What it validates |
|------|------|-------------------|
| `test_same_upload_twice_no_duplicates` | `test_idempotent_ingestion_extended.py` | Entity counts unchanged on identical re-upload |
| `test_changed_upload_creates_new_version_only` | `test_idempotent_ingestion_extended.py` | Content change adds version + chunks, not documents |
| `test_ingestion_state_events_logged` | `test_idempotent_ingestion_extended.py` | Ingestion run events recorded through completion |
| `test_deterministic_chunk_ids_on_rechunk` | `test_idempotent_ingestion_extended.py` | Chunk IDs match deterministic formula |
| `test_no_duplicate_vectors_on_reindex` | `test_idempotent_ingestion_extended.py` | Qdrant point count unchanged on duplicate upload |
| `test_changed_upload_versioning` | `test_changed_upload_versioning.py` | Modified upload increments versions/chunks only |
| `test_retry_recovery` | `test_retry_recovery.py` | Safe re-ingest after completion; no entity corruption |

#### Security & Access Control

| Test | File | What it validates |
|------|------|-------------------|
| `test_unauthorized_access` | `test_unauthorized_access.py` | Unknown contract → 404; missing header → 422; cross-contract delete → 404 |
| `test_unauthorized_contract_access` | `test_idempotent_ingestion_extended.py` | Wrong contract on delete; search without header |
| `test_qdrant_contract_guard_integration` | `test_idempotent_ingestion_extended.py` | Qdrant search with `None` contract_id raises `SecurityError` |

#### Evidence & Answer Quality

| Test | File | What it validates |
|------|------|-------------------|
| `test_evidence_freshness` | `test_evidence_freshness.py` | v1 evidence stale (`superseded`) after upload; new answers use fresh evidence only |
| `test_no_evidence_no_answer` | `test_no_evidence_no_answer.py` | After delete, answer is `insufficient_evidence` with empty evidence — no fabrication |

#### Validation & Failure Recovery

| Test | File | What it validates |
|------|------|-------------------|
| `test_validation_gates` | `test_validation_gates.py` | All 8 post-ingestion validation gates pass on completed version |
| `test_failed_parse_retry` | `test_failed_parse_retry.py` | Simulated parse failure → `failed`; retry with real parser completes |
| `test_qdrant_partial_failure` | `test_qdrant_partial_failure.py` | Simulated Qdrant upsert failure → `IndexingError`; retry succeeds |
| `test_fts_partial_failure` | `test_fts_partial_failure.py` | Simulated FTS gate failure blocks indexing; recovery after fix |

### Unit Tests (20) — Pure Logic, No Docker

| Theme | Tests | What they validate |
|-------|-------|-------------------|
| **Deterministic hashing** | `test_deterministic_hashing`, identity suite | SHA-256 stable, content-sensitive, 64-char hex |
| **Deterministic IDs** | `test_chunk_id_stability`, `test_element_id_stability`, identity suite | Chunk/element IDs reproducible; change when content changes |
| **Canonical URI** | `test_canonical_uri_normalization`, identity suite | Upload URI lowercasing, tracking-param stripping, slash normalization |
| **Parser validation** | `test_parser_validation`, identity suite | Valid manifest passes; empty input fails with error codes |
| **Qdrant contract guard** | `test_qdrant_contract_guard`, identity suite | Search without contract_id raises `SecurityError`; point ID = chunk ID |
| **Ingestion state machine** | `test_valid_forward_transitions`, `test_invalid_backward_transition`, `test_none_current_allows_initial` | Forward transitions allowed; backward transitions rejected |

### Test Coverage Map

| Platform guarantee | Tests that prove it |
|--------------------|---------------------|
| Contract isolation | `test_contract_isolation_end_to_end`, `test_e2e_evidence_platform_acceptance`, `test_unauthorized_access`, `test_qdrant_contract_guard*` |
| Ingestion idempotency | `test_ingestion_idempotency`, `test_idempotent_ingestion_extended` (×5), `test_retry_recovery`, `test_e2e_*` |
| Version supersession | `test_ingestion_idempotency`, `test_changed_upload_versioning`, `test_evidence_freshness` |
| Document delete | `test_document_delete_cleanup`, `test_e2e_*`, `test_no_evidence_no_answer` |
| No fabricated answers | `test_no_evidence_no_answer`, `test_e2e_*` |
| Failure recovery | `test_failed_parse_retry`, `test_qdrant_partial_failure`, `test_fts_partial_failure`, `test_retry_recovery` |
| Validation gates | `test_validation_gates` |
| Deterministic identity | All unit tests in `tests/unit/` |

---

## 7. Optional Tooling

```bash
# Celery monitoring UI
docker compose --profile tools up -d flower
# → http://localhost:5555

# MinIO console (browse uploaded files)
# → http://localhost:9001  (user: snap / snapsecret)

# View worker logs
docker compose logs -f parser_worker embedding_worker

# View all service logs
docker compose logs -f
```

---

## 8. What's Built vs. Planned

### Built & Tested (MVP)

- [x] Contract-scoped document ingestion pipeline
- [x] Idempotent upload (content-hash dedup at every layer)
- [x] Deterministic element/chunk/vector IDs
- [x] Version supersession on content change
- [x] Hybrid retrieval (PostgreSQL FTS + Qdrant + RRF)
- [x] Evidence-backed Q&A with Ollama
- [x] Evidence ledger (prompt runs, citations, retrieval trace, freshness)
- [x] Evidence staleness tracking (`superseded`, `deleted`, etc.)
- [x] `insufficient_evidence` answers (no fabricated citations)
- [x] Document soft-delete with vector purge
- [x] Contract isolation (tested end-to-end)
- [x] 8 post-ingestion validation gates
- [x] Ingestion state machine with event logging
- [x] Failure recovery (parse, Qdrant, FTS partial failures)
- [x] Qdrant contract guard (SecurityError on missing contract_id)
- [x] Docker Compose full stack
- [x] Alembic migrations (auto-applied on API start)
- [x] **42-test suite** (20 unit + 22 integration)

### Schema Only (No REST API Yet)

| Feature | Status |
|---------|--------|
| Users / JWT auth | Schema only |
| Contract memberships / roles | Schema only |
| Templates / drafts / reviews | Schema only |
| External source sync (SharePoint, etc.) | Schema + beat worker scaffold |
| Contract CRUD API | Not built — seed via SQL for now |

### Planned

| Feature | See |
|---------|-----|
| GraphRAG | [`ROADMAP.md`](./ROADMAP.md) — document elements are GraphRAG-ready |
| Auth + membership enforcement | Phase 2 in roadmap |
| Template-driven drafting + human review | Phase 5–6 in roadmap |

---

## 9. Explaining SNAP to Different Audiences

### For Product / Business

> SNAP is a multi-tenant document intelligence platform. Upload contracts and policies, ask questions, get answers with citations — or an explicit "insufficient evidence" response when nothing supports the answer. Each client (contract) is fully isolated. Every answer is auditable: you can see exactly which document paragraph supported it, and whether that evidence is still current or has been superseded.

### For Engineering

> FastAPI + Celery pipeline ingests docs into Postgres chunks and Qdrant vectors. Retrieval is hybrid FTS + semantic with RRF fusion. Evidence ledger in Postgres with freshness/staleness tracking. Contract isolation enforced at DB, vector store, and object storage layers. Idempotent ingestion via content hashing and deterministic IDs. Eight validation gates and a state machine guard pipeline integrity. 42 automated tests cover isolation, idempotency, delete, failure recovery, and evidence quality.

### For Ops / DevOps

> Single `docker compose up` runs 11 services. API auto-migrates on start. Postgres is source of truth; Qdrant and MinIO are rebuildable. Workers scale independently per pipeline stage. Run `./scripts/run_integration_tests.sh` to gate deployments — 22 integration tests against live services, 20 unit tests without Docker.

### For Security / Compliance

> Hard tenant boundary via `contract_id` on every entity. Cross-contract access returns 404. Qdrant operations fail closed without contract_id. Soft-delete preserves audit trail. Evidence items record freshness, scores, staleness reason, and exclusion from new answers. Cross-contract retrieval is tested and fails closed. Answers without evidence return `insufficient_evidence` — no fabricated citations.

### For QA

> Two test tiers: `pytest tests/unit` (20 tests, no infra) and `pytest tests/integration -m integration` (22 tests, needs Docker). The master acceptance test is `test_e2e_evidence_platform_acceptance` — it exercises the full lifecycle: upload → answer → update → stale evidence → isolation → delete → no-evidence answer. All 42 tests must pass.

---

## 10. Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| `Contract not found` | No contract seeded | Create a contract in Postgres (Step 5) |
| Upload returns `queued: true` but status stays `pending` | Workers not running | `docker compose logs parser_worker` |
| Answer fails or times out | Ollama models not pulled | Run Step 3 (pull models) |
| Empty search results | Ingestion not complete, or query doesn't match content | Wait for `status: complete`; try terms from the document |
| `insufficient_evidence` on every query | Document deleted, superseded, or no matching content | Check ingestion status and document content |
| Port conflicts | Another service using the port | Change ports in `.env` (e.g. `API_PORT=8001`) |
| Migration errors on start | Stale DB state | `docker compose down -v` then restart (destroys data) |
| Worker OOM during parsing | Large PDF + low memory | Increase Docker memory limit |
| Integration tests skip | Services not running | `docker compose up -d postgres redis qdrant minio` |

---

## 11. Quick Reference

### Service URLs

| What | URL |
|------|-----|
| API + Swagger docs | http://localhost:8000/docs |
| Health | http://localhost:8000/health |
| MinIO console | http://localhost:9001 |
| Qdrant dashboard | http://localhost:6333/dashboard |
| Flower (optional) | http://localhost:5555 |
| Ollama | http://localhost:11434 |

### Default Credentials (Local Only)

| Service | User | Password |
|---------|------|----------|
| PostgreSQL | `snap` | `snap` |
| MinIO | `snap` | `snapsecret` |
| Redis | — | no auth |

### Key Environment Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `API_PORT` | `8000` | API listen port |
| `POSTGRES_DB` | `snap` | Database name |
| `OLLAMA_EMBEDDING_MODEL` | `nomic-embed-text` | Embedding model |
| `OLLAMA_GENERATION_MODEL` | `llama3.1:8b` | Answer generation model |
| `RETRIEVAL_TOP_K` | `8` | Candidates per search source |
| `QDRANT_ISOLATION_STRATEGY` | `collection_per_contract` | Vector tenant isolation |

### Tech Stack

FastAPI · PostgreSQL · SQLAlchemy · Alembic · Redis · Celery · Qdrant · MinIO · Ollama · Docker · pytest

---

*Last updated: June 2026 — MVP phase, 42 tests passing*
