# SNAP — Architecture Overview

SNAP is a **contract-scoped AI Knowledge Operations Platform**. A *contract* is
the hard tenancy boundary: every piece of data, every vector, every blob, and
every LLM interaction belongs to exactly one contract and may never leak across
that boundary.

This document covers the high-level architecture. Companion docs:

- [`DATA_MODEL.md`](./DATA_MODEL.md) — entities, relationships, scoping rules.
- [`SERVICE_BOUNDARIES.md`](./SERVICE_BOUNDARIES.md) — bounded contexts & ownership.
- [`ROADMAP.md`](./ROADMAP.md) — phased delivery plan.

---

## 1. Design Goals (and how the architecture serves them)

| Goal | Architectural mechanism |
|------|-------------------------|
| **1. Contract Isolation** | `contract_id` on every domain row; repository layer forces a contract filter on *every* query; per-contract Qdrant collections; contract-prefixed object-storage keys; scope carried per request and validated against membership. |
| **2. Ingestion Idempotency** | Content-addressed `document_versions.content_hash`; Redis idempotency keys; `sync_runs` track each source pull; re-ingesting identical content is a no-op. |
| **3. Evidence-based Retrieval** | Retrieval emits `evidence_items` (chunk + score + span); answers must bind to evidence through `answer_citations`; nothing is asserted without a traceable source. |
| **4. Future GraphRAG** | `document_elements` are first-class, typed, ordered nodes; a thin adjacency layer can be added later without reshaping documents/chunks; retrieval is abstracted behind a strategy interface. |

---

## 2. Logical Planes

The system is organized into four planes. Compute scales independently of state.

- **Application plane** — FastAPI API (synchronous request/response) and Celery
  workers (asynchronous pipelines). Same code image, different entrypoints.
- **Data plane** — PostgreSQL (system of record), Redis (broker/cache/locks),
  Qdrant (vectors), MinIO (raw blobs).
- **Model plane** — Ollama (embeddings + generation), isolated so it can be
  swapped or moved to GPU hosts without touching application logic.
- **Control plane** — Alembic migrations, Celery beat schedules, audit trail.

---

## 3. High-Level Architecture Diagram

```mermaid
flowchart TB
    subgraph Client
        UI[Web / API Clients]
    end

    subgraph App["Application Plane"]
        API["FastAPI API<br/>(auth, tenancy, sync request/response)"]
        WORK["Celery Workers<br/>(ingestion · parsing · embedding · generation)"]
        BEAT["Celery Beat<br/>(scheduled source sync)"]
    end

    subgraph Data["Data Plane"]
        PG[("PostgreSQL<br/>system of record")]
        RDS[("Redis<br/>broker · cache · locks · idempotency")]
        QD[("Qdrant<br/>per-contract vector collections")]
        OBJ[("MinIO<br/>raw documents / assets")]
    end

    subgraph Model["Model Plane"]
        OLL["Ollama<br/>embeddings + generation"]
    end

    UI -->|"HTTPS + X-Contract-Id + JWT"| API

    API -->|read/write contract-scoped rows| PG
    API -->|cache / idempotency| RDS
    API -->|enqueue jobs| RDS
    API -->|vector search| QD
    API -->|presigned get/put| OBJ
    API -->|generation| OLL

    BEAT -->|enqueue scheduled sync| RDS
    RDS -->|deliver tasks| WORK

    WORK -->|persist documents/chunks| PG
    WORK -->|store/fetch blobs| OBJ
    WORK -->|upsert vectors| QD
    WORK -->|embeddings + generation| OLL
    WORK -->|locks / idempotency keys| RDS

    API -.->|append| AUD[[audit_events]]
    WORK -.->|append| AUD
    AUD --- PG
```

### Request path (synchronous)
1. Client calls the API with a JWT and an `X-Contract-Id` header.
2. Auth middleware resolves the user; tenancy dependency verifies the user has a
   `contract_membership` for the requested contract and pins the scope.
3. Handler runs through the contract-scoped repository layer.
4. For Q&A: retrieval queries Qdrant (contract collection) → builds
   `evidence_items` → generation via Ollama → `answer` + `answer_citations`.

### Ingestion path (asynchronous)
1. A `source` is registered for a contract. Beat (or a manual trigger) opens a
   `sync_run`.
2. Worker pulls candidate documents; for each, computes a `content_hash`.
3. Idempotency gate (Redis key + `content_hash` lookup): unchanged content is
   skipped; changed content creates a new `document_version`.
4. Parsing → `document_elements`; chunking → `chunks`; embedding (Ollama) →
   vectors upserted to Qdrant with a `chunk_vectors` pointer row in Postgres.
5. `sync_run` is finalized with counts; `audit_events` recorded throughout.

---

## 4. Key Architecture Decisions

- **Monorepo, modular service layer, single deployable image.** API and workers
  ship from one codebase to keep models/repositories consistent. Bounded
  contexts are enforced by module boundaries (`app/services/*`), not yet by
  network boundaries — this keeps early velocity high while leaving a clean
  seam to extract microservices later.
- **PostgreSQL is the single source of truth.** Qdrant and MinIO are derived,
  rebuildable stores. Vectors and blobs can be regenerated from Postgres +
  source content, so backups center on Postgres.
- **Vectors live in Qdrant; metadata lives in Postgres.** `chunk_vectors` holds
  the pointer (collection, point id, model, dim) so the relational model stays
  authoritative and the vector store stays replaceable.
- **Contract scope is defense-in-depth.** Enforced at the API (membership
  check), the repository (mandatory filter), the vector store (collection per
  contract), and storage (key prefix). A bug in any one layer does not by itself
  cause a cross-contract leak.
- **Idempotency is content-addressed.** Re-running a sync, retrying a failed
  task, or re-uploading the same file converges to the same state.
- **Retrieval is strategy-pluggable.** The v1 strategy is dense vector search;
  GraphRAG is an additional strategy behind the same interface, so adopting it
  later does not require reshaping documents, chunks, or the API.

See [`SERVICE_BOUNDARIES.md`](./SERVICE_BOUNDARIES.md) for ownership details.
