# SNAP — Development Roadmap

Phased plan. Each phase is independently shippable and leaves the system in a
working state. Goals tracked: **(I)** Isolation, **(II)** Idempotency,
**(III)** Evidence, **(IV)** GraphRAG.

---

## Phase 0 — Foundations *(scaffolding — this commit)*
- Repository layout, Docker images, `docker-compose`, env contract.
- Architecture, data-model, and service-boundary docs.
- **Exit:** `docker compose up` brings up all infra; project structure agreed.

## Phase 1 — Platform Skeleton & Tenancy  → **(I)**
- Settings (`pydantic-settings`), DB session, declarative `Base`, structured
  logging, health/readiness endpoints.
- Alembic baseline migration for `contracts`, `users`, `contract_memberships`.
- Auth (JWT) + tenancy dependency: resolve `X-Contract-Id`, verify membership,
  build `ContractScope`.
- Contract-scoped repository base (mandatory `contract_id` filter; fail-closed).
- **Exit:** authenticated, contract-scoped CRUD on contracts/users/memberships
  with isolation enforced and tested.

## Phase 2 — Ingestion & Idempotency  → **(I, II)**
- Migrations for `sources`, `sync_runs`, `documents`, `document_versions`.
- Object-storage client (MinIO) with contract-prefixed keys.
- Celery app + `ingestion` queue; Beat schedule for enabled sources.
- Content-hash versioning + Redis idempotency keys; safe retries.
- `audit_events` table + audit hooks on ingestion.
- **Exit:** registering a source and syncing twice yields no duplicate versions;
  retries are no-ops.

## Phase 3 — Parsing & Element Extraction  → **(I, IV-prep)**
- Migration for `document_elements` (typed, ordered, hierarchical).
- `parsing` queue: blob → elements; chained after a new `document_version`.
- **Exit:** versions decompose into queryable, ordered elements per contract.

## Phase 4 — Chunking, Embedding & Vector Store  → **(I, II)**
- Migrations for `chunks`, `chunk_vectors`.
- Ollama embedding client; Qdrant collection lifecycle
  (`collection_per_contract`).
- `embedding` queue: chunk → embed → upsert → pointer rows; idempotent on
  `chunk.content_hash`.
- **Exit:** chunks are searchable in Qdrant; re-embedding identical chunks is a
  no-op; cross-contract search is impossible.

## Phase 5 — Evidence-based Retrieval & Generation  → **(I, III)**
- Migrations for `prompt_runs`, `evidence_items`, `answers`, `answer_citations`.
- Retrieval strategy interface + dense vector strategy → `evidence_items`.
- Generation: retrieve → prompt → Ollama → answer + **mandatory** citations;
  flag ungrounded output.
- **Exit:** Q&A endpoint returns answers with traceable citations; token usage
  and latency recorded on prompt runs.

## Phase 6 — Drafting & Review (HITL)  → **(I, III)**
- Migrations for `templates`, `drafts`, `reviews`.
- Template-driven generation; review/approval workflow over drafts and answers.
- **Exit:** users create drafts from templates and route them through review.

## Phase 7 — Hardening & Observability
- Rate limiting, request/worker metrics, tracing, structured audit dashboards.
- Backup/restore runbook (Postgres-centric; Qdrant/MinIO rebuildable).
- Per-contract usage quotas; isolation test suite in CI.
- **Exit:** production-readiness checklist met.

## Phase 8 — GraphRAG  → **(IV)**
- Adjacency/edge layer over `document_elements` (`GRAPH_BACKEND=postgres` first).
- Entity/relation extraction during parsing; community/summary nodes.
- GraphRAG retrieval strategy behind the existing interface (`GRAPHRAG_ENABLED`).
- **Exit:** retrieval can traverse the graph and still emits standard
  `evidence_items` — answers and citations are unchanged downstream.

---

## Dependency Flow
```mermaid
flowchart LR
    P0[P0 Foundations] --> P1[P1 Tenancy]
    P1 --> P2[P2 Ingestion]
    P2 --> P3[P3 Parsing]
    P3 --> P4[P4 Embedding]
    P4 --> P5[P5 Retrieval+Gen]
    P5 --> P6[P6 Drafting]
    P5 --> P7[P7 Hardening]
    P3 --> P8[P8 GraphRAG]
    P4 --> P8
    P5 --> P8
```

## Cross-cutting (every phase)
- Contract isolation tests accompany each new entity.
- Alembic migration per schema change; API container owns `upgrade head`.
- Audit events for every state-changing action.
