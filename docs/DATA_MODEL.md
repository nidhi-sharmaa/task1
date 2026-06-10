# SNAP — Data Model

## Conventions (apply to every entity unless noted)

- **`id`** — UUID v7 primary key (time-ordered, index-friendly).
- **`contract_id`** — FK → `contracts.id`. Present on **every** domain entity
  except `contracts` itself (which *is* the scope) and `users` (global identity;
  scoped through `contract_memberships`). Indexed, and the leading column of
  most composite indexes.
- **`created_at` / `updated_at`** — timezone-aware timestamps; `updated_at`
  maintained on write.
- **Soft delete** — `deleted_at` (nullable) where retention/audit requires it.
- **All repository queries are filtered by `contract_id`.** A query without a
  contract filter is a bug; `ENFORCE_CONTRACT_SCOPE=true` makes it fail loudly.

> Scope legend below: **Global** = no `contract_id`; **Scoped** = has
> `contract_id` + `created_at` + `updated_at`.

---

## Entity Relationship Diagram

```mermaid
erDiagram
    contracts ||--o{ contract_memberships : has
    users ||--o{ contract_memberships : joins
    contracts ||--o{ sources : owns
    sources ||--o{ sync_runs : triggers
    contracts ||--o{ documents : owns
    sync_runs ||--o{ documents : produces
    documents ||--o{ document_versions : versions
    document_versions ||--o{ document_elements : parsed_into
    document_elements ||--o{ chunks : chunked_into
    chunks ||--|| chunk_vectors : embedded_as
    contracts ||--o{ prompt_runs : scopes
    prompt_runs ||--o{ evidence_items : retrieves
    prompt_runs ||--o{ answers : yields
    answers ||--o{ answer_citations : cites
    evidence_items ||--o{ answer_citations : referenced_by
    chunks ||--o{ evidence_items : sourced_from
    contracts ||--o{ templates : owns
    templates ||--o{ drafts : instantiates
    drafts ||--o{ reviews : reviewed_by
    answers ||--o{ reviews : reviewed_by
    contracts ||--o{ audit_events : records
```

---

## Tenancy & Identity

### `contracts` — *the tenancy root*
The isolation boundary. Owns a logical namespace across Postgres rows, one
Qdrant collection, and an object-storage prefix.
Fields: `id`, `name`, `slug`, `status`, `settings (jsonb)`, `created_at`,
`updated_at`. **(Global — defines scope)**

### `users` — **Global**
Identity that can span multiple contracts.
Fields: `id`, `email`, `hashed_password`, `full_name`, `is_active`,
`created_at`, `updated_at`. *(No `contract_id`; access is via memberships.)*

### `contract_memberships` — **Scoped**
Join of user ↔ contract with a role; the authority for scope checks.
Fields: `id`, `contract_id`, `user_id`, `role (owner|admin|editor|viewer)`,
`status`, `created_at`, `updated_at`. Unique on `(contract_id, user_id)`.

---

## Ingestion & Idempotency

### `sources` — **Scoped**
A configured origin of documents (upload, web, S3, connector).
Fields: `id`, `contract_id`, `type`, `name`, `config (jsonb)`,
`schedule (cron, nullable)`, `is_enabled`, `last_synced_at`, `created_at`,
`updated_at`.

### `sync_runs` — **Scoped** *(idempotency ledger)*
One execution of pulling from a source.
Fields: `id`, `contract_id`, `source_id`, `status (queued|running|succeeded|failed)`,
`trigger (scheduled|manual)`, `idempotency_key`, `stats (jsonb: discovered/new/updated/skipped/failed)`,
`started_at`, `finished_at`, `error`, `created_at`, `updated_at`.
Unique on `(source_id, idempotency_key)` to make retries safe.

### `documents` — **Scoped**
The stable logical document (its versions hold content).
Fields: `id`, `contract_id`, `source_id`, `external_ref`, `title`,
`mime_type`, `current_version_id`, `created_at`, `updated_at`.
Unique on `(contract_id, source_id, external_ref)`.

### `document_versions` — **Scoped** *(content-addressed)*
An immutable snapshot of document content.
Fields: `id`, `contract_id`, `document_id`, `version_no`,
`content_hash (sha256)`, `storage_key`, `byte_size`, `metadata (jsonb)`,
`created_at`, `updated_at`.
**Unique on `(document_id, content_hash)`** — identical content never produces a
new version (idempotency at the content layer).

---

## Parsing → Chunking → Vectors (GraphRAG-ready)

### `document_elements` — **Scoped** *(future graph nodes)*
Typed, ordered structural units from parsing (heading, paragraph, list, table,
figure, …). Designed so an adjacency/edge table can be layered on later without
reshaping anything.
Fields: `id`, `contract_id`, `document_version_id`, `element_type`,
`order_index`, `parent_element_id (nullable, self-FK)`, `text`,
`bbox/page (jsonb, nullable)`, `metadata (jsonb)`, `created_at`, `updated_at`.

### `chunks` — **Scoped**
Retrieval-sized units derived from one or more elements; carry span info for
evidence highlighting.
Fields: `id`, `contract_id`, `document_version_id`, `element_id (nullable)`,
`chunk_index`, `text`, `token_count`, `char_start`, `char_end`,
`content_hash`, `created_at`, `updated_at`.

### `chunk_vectors` — **Scoped** *(pointer to Qdrant)*
Postgres stays authoritative; the vector lives in Qdrant.
Fields: `id`, `contract_id`, `chunk_id`, `collection`, `point_id`,
`embedding_model`, `dim`, `status (pending|indexed|failed)`, `indexed_at`,
`created_at`, `updated_at`. Unique on `chunk_id`.

> **Qdrant isolation:** strategy is configurable via
> `QDRANT_ISOLATION_STRATEGY`. Default `collection_per_contract`
> (`contract_<id>`). Alternative `shared_with_payload_filter` always applies a
> mandatory `contract_id` payload filter. Either way, a query without a contract
> constraint is rejected.

---

## Retrieval, Generation & Evidence

### `prompt_runs` — **Scoped**
One LLM invocation (a question, a draft generation, etc.) — the observability
and reproducibility anchor.
Fields: `id`, `contract_id`, `user_id`, `kind (qa|draft|summarize)`,
`input_text`, `model`, `params (jsonb)`, `retrieval_strategy`,
`status`, `latency_ms`, `token_usage (jsonb)`, `created_at`, `updated_at`.

### `evidence_items` — **Scoped** *(grounding)*
Concrete pieces of retrieved support for a prompt run.
Fields: `id`, `contract_id`, `prompt_run_id`, `chunk_id`, `score`, `rank`,
`snippet`, `span (jsonb)`, `created_at`, `updated_at`.

### `answers` — **Scoped**
A generated response, always tied to its prompt run.
Fields: `id`, `contract_id`, `prompt_run_id`, `text`, `model`,
`confidence (nullable)`, `is_grounded (bool)`, `created_at`, `updated_at`.

### `answer_citations` — **Scoped** *(answer ↔ evidence binding)*
Links spans of an answer to the evidence that supports them. This is what makes
retrieval *evidence-based*: no citation ⇒ ungrounded claim.
Fields: `id`, `contract_id`, `answer_id`, `evidence_item_id`,
`answer_span (jsonb)`, `created_at`, `updated_at`.

---

## Drafting & Review

### `templates` — **Scoped**
Reusable prompt/draft scaffolds.
Fields: `id`, `contract_id`, `name`, `kind`, `body`, `variables (jsonb)`,
`version`, `is_active`, `created_at`, `updated_at`.

### `drafts` — **Scoped**
A generated artifact (often from a template + a prompt run).
Fields: `id`, `contract_id`, `template_id (nullable)`, `prompt_run_id (nullable)`,
`title`, `content`, `status (draft|in_review|approved|rejected)`,
`created_by`, `created_at`, `updated_at`.

### `reviews` — **Scoped**
Human evaluation of a draft or an answer (governance / HITL).
Fields: `id`, `contract_id`, `subject_type (draft|answer)`, `subject_id`,
`reviewer_id`, `decision (approved|rejected|changes_requested)`, `comment`,
`created_at`, `updated_at`.

---

## Governance

### `audit_events` — **Scoped** *(append-only)*
Immutable trail of significant actions across all contexts.
Fields: `id`, `contract_id`, `actor_id (nullable for system)`, `action`,
`entity_type`, `entity_id`, `metadata (jsonb)`, `ip (nullable)`, `created_at`,
`updated_at`. Insert-only; never updated or hard-deleted.

---

## Indexing Notes
- Lead composite indexes with `contract_id` (e.g. `(contract_id, created_at)`,
  `(contract_id, source_id, external_ref)`).
- Hash columns (`content_hash`) are indexed to make idempotency lookups O(1)-ish.
- `audit_events (contract_id, created_at)` and
  `prompt_runs (contract_id, created_at)` support time-range governance queries.
