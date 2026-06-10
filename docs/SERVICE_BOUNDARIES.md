# SNAP — Service Boundaries

Bounded contexts are implemented as modules under `app/services/*`. Each owns a
set of entities, exposes a narrow interface to the API and to Celery tasks, and
goes through the contract-scoped repository layer. They are *logical* services
today (one deployable image) with clean seams for future extraction.

```mermaid
flowchart LR
    subgraph Edge
        API[API Layer<br/>app/api]
    end
    subgraph Contexts["Bounded Contexts (app/services)"]
        TEN[Tenancy]
        ING[Ingestion]
        PAR[Parsing]
        EMB[Embedding]
        RET[Retrieval]
        GEN[Generation]
        DRF[Drafting & Review]
        AUD[Audit]
    end
    API --> TEN & ING & RET & GEN & DRF
    ING --> PAR --> EMB
    RET --> EMB
    GEN --> RET
    DRF --> GEN
    TEN -. scope guard .- ING & PAR & EMB & RET & GEN & DRF & AUD
    AUD -. observes .- ING & GEN & DRF & TEN
```

---

## 1. Tenancy  (`app/services/tenancy`)
- **Owns:** `contracts`, `users`, `contract_memberships`.
- **Responsibility:** authentication, contract resolution from `X-Contract-Id`,
  membership/role authorization, and providing the *scope guard* every other
  context depends on.
- **Interface:** `resolve_scope(user, contract_id) -> ContractScope`,
  membership/role checks, contract CRUD.
- **Boundary rule:** the only context allowed to mint a `ContractScope`.

## 2. Ingestion  (`app/services/ingestion`)
- **Owns:** `sources`, `sync_runs`, `documents`, `document_versions`.
- **Responsibility:** register sources, run idempotent syncs, content-hash and
  version documents, persist raw blobs to object storage, hand off to parsing.
- **Async:** Celery queue `ingestion`. Triggered by Beat (schedule) or API.
- **Boundary rule:** sole writer of `document_versions`; enforces content-hash
  idempotency and Redis idempotency keys.

## 3. Parsing  (`app/services/parsing`)
- **Owns:** `document_elements`.
- **Responsibility:** turn a `document_version` blob into typed, ordered,
  hierarchical elements (GraphRAG-ready nodes).
- **Async:** Celery queue `parsing`. Consumes ingestion output.

## 4. Embedding  (`app/services/embedding`)
- **Owns:** `chunks`, `chunk_vectors`; manages Qdrant collections.
- **Responsibility:** chunk elements, request embeddings from Ollama, upsert
  vectors into the contract's Qdrant collection, keep `chunk_vectors` pointers
  in sync.
- **Async:** Celery queue `embedding`.
- **Boundary rule:** only context that talks to Qdrant for writes; guarantees
  contract-collection routing.

## 5. Retrieval  (`app/services/retrieval`)
- **Owns:** `evidence_items`; strategy registry (dense vector now, GraphRAG
  later).
- **Responsibility:** given a query + contract scope, fetch and rank candidate
  chunks, materialize `evidence_items` with scores/spans.
- **Boundary rule:** read-only over chunks/vectors; produces the grounding that
  generation must cite. Pluggable via `retrieval_strategy`.

## 6. Generation  (`app/services/generation`)
- **Owns:** `prompt_runs`, `answers`, `answer_citations`.
- **Responsibility:** orchestrate retrieval → prompt assembly → Ollama
  generation → bind answer spans to evidence via citations; record token usage
  and latency on the prompt run.
- **Boundary rule:** must attach `answer_citations` for grounded answers;
  ungrounded output is flagged (`is_grounded=false`).

## 7. Drafting & Review  (`app/services/drafting`)
- **Owns:** `templates`, `drafts`, `reviews`.
- **Responsibility:** template-driven generation, human-in-the-loop review and
  approval workflows over drafts and answers.

## 8. Audit  (`app/services/audit`)
- **Owns:** `audit_events`.
- **Responsibility:** append-only recording of significant actions across all
  contexts. Cross-cutting; invoked by everyone, mutated by no one.

---

## Infrastructure ownership

| Concern | Owner module | Notes |
|--------|--------------|-------|
| Schema migrations | API container only | Workers never migrate. |
| Qdrant writes | Embedding | Contract-collection routing centralized here. |
| Object storage writes | Ingestion | Contract-prefixed keys. |
| Redis idempotency / locks | Ingestion (+ shared helper) | TTL via `IDEMPOTENCY_KEY_TTL_SECONDS`. |
| Ollama access | Embedding (embeddings) + Generation (completions) | Behind `app/integrations/ollama`. |

## Extraction path (future microservices)
Because each context already (a) owns its tables, (b) talks to others through
explicit interfaces, and (c) routes data access through repositories, a context
can be lifted into its own service by replacing in-process calls with RPC and
giving it its own deployment — without a data-model rewrite. Likely first
candidates to extract under load: **Embedding** and **Generation** (GPU/compute
heavy).
