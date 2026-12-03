# Smart Tourism Platform — System Architecture and Cross-Database Integration

**Status:** proposed architecture for the TABDD Week 9 discussion; implementation and benchmark results are pending.  
**Companion documents:** `docs/modeling/workloads.md`, `docs/modeling/relational-model.md`, `docs/modeling/mongodb-model.md`, `docs/modeling/vector-model.md`.  
**Scope:** Portugal-focused proof of concept, using Python and three persistence engines.

## 1. Architectural choice

The project adopts **Application-Coordinated Polyglot Persistence** (TABDD T07): one Python application coordinates independent persistence systems through explicit data-access modules. Each system is selected for its data model and workloads, not because the project requires three database logos.

- **PostgreSQL + PostGIS:** authoritative structured data, relational integrity, destination→POI hierarchy, user data, favorites/preferences, geographic queries, and *derived* rating projections.
- **MongoDB:** authoritative review content and activity events, with query-driven document schemas and indexes.
- **Qdrant:** derived POI embeddings and filter payloads for semantic similarity and geo/category filters; not the authoritative POI catalog.

**Chosen implementation stack (proposed):** Streamlit frontend, FastAPI backend, Python data-access modules, a PostgreSQL-backed `background_jobs` table consumed by retryable workers, and Docker Compose for local deployment. The PoC uses a demo-user selector rather than secure production authentication. No distributed ACID transaction across these databases is assumed.

## 2. High-level architecture

```mermaid
flowchart TB
    U[User] --> UI[Streamlit UI]
    UI --> API[FastAPI / Python backend]

    subgraph APP[Application-coordinated services]
      CAT[Catalog & Geo service]
      ACC[Profiles & Favorites service]
      REV[Reviews & Activity service]
      SEARCH[Semantic Search service]
      REC[Recommendation service]
      SYNC[Background job worker + reconciliation]
    end

    API --> CAT
    API --> ACC
    API --> REV
    API --> SEARCH
    API --> REC
    CAT --> PG[(PostgreSQL + PostGIS)]
    ACC --> PG
    REV --> MG[(MongoDB)]
    REV --> PG
    SEARCH --> QD[(Qdrant)]
    SEARCH --> PG
    REC --> PG
    REC --> MG
    REC --> QD
    SYNC <--> PG
    SYNC <--> MG
    SYNC <--> QD
```

The services above are **logical Python modules**, not separately deployed microservices. Integrations combine results **in the application**, using stable shared identifiers, batched reads, and explicit consistency policies.

## 3. Data ownership and identity

| Entity or projection | Primary owner | External references / derived copies |
|---|---|---|
| User, Destination, Category, POI | PostgreSQL | MongoDB reviews/events reference IDs; Qdrant POI payload uses ID and selected category/destination/location fields. `destinations.deleted_at` and `points_of_interest.deleted_at` govern public visibility |
| User preferences and POI favorites | PostgreSQL | Read by recommendation logic |
| Review and review text | MongoDB | `target_type` (`poi` or `destination`) + `target_id` reference the relational catalog; rating aggregates are copied into PostgreSQL |
| Activity event | MongoDB | `user_id`, event-specific `poi_id` references PostgreSQL |
| POI embedding | Qdrant | Stable ID mapped to PostgreSQL POI UUID; regenerable from canonical catalog text |
| Rating count and average | PostgreSQL (projection) | Computed from authoritative MongoDB reviews; *not* independent truth |
| Background jobs (`background_jobs`) | PostgreSQL | Durable work queue for vector upsert/deletion, rating refresh, account deletion, and retries; not business data |

**Core structural rules:** A destination has zero or more POIs; each POI has exactly **one** `destination_id` FK and one primary category (`category_id`). Destinations and POIs can both be reviewed in MongoDB. Users save destinations in `destination_favorites`. The existing POI favourites in `favorites` continue to feed W05. User preferences refer to category rows.

**Scale assumptions, not measurements:** ~300 destinations; 20,000 POIs / embeddings; 50,000 users; 500,000 reviews; 5 million synthetic activity events. At 100,000 new events/day, 5 million events represent about **50 days** without expiry; actual activity retention is proposed as **12 months**. Do not present these assumptions as an already loaded dataset.

## 4. Application components and data access

| Module | Responsibilities | Main workloads |
|---|---|---|
| Catalog / Geo | List destinations and POIs, detail lookups, category/destination filtering, `ST_DWithin` and nearest-neighbor ordering | W01, W02, W03 |
| Accounts / Favorites | Demo profiles, category preferences and saved destinations | W06, W07, W10 |
| Reviews / Activity | Validate target against relational catalog; store/retrieve reviews, store events, enforce per-review author check | W02, W08, W09 |
| Semantic Search | Encode queries, Qdrant filtered similarity search, hydrate valid POI IDs from PostgreSQL | W04 |
| Recommendations | Build preference vector from favorites and views; Qdrant search; PostgreSQL result filtering; cold-start fallback | W05 |
| Synchronization | Imports, embeddings, review-statistics refresh, deletion/anonymization, reconciliation | B01–B06 |

The application may use a repository/adapter per database to keep persistence-specific operations isolated, as discussed in the T07 teaching material. PostgreSQL and MongoDB async reads for W05 can run concurrently using `asyncio.gather` (with async-capable drivers and independent queries); Qdrant ranking then runs after the required user context is obtained. The 700 ms p95 is an **unverified design target**, not a measured guarantee.

## 5. Required cross-database feature flows

### 5.1 W02 — POI/destination details + latest reviews (PostgreSQL + MongoDB)

```mermaid
sequenceDiagram
    participant UI as Streamlit
    participant API as Python backend
    participant PG as PostgreSQL
    participant MG as MongoDB
    UI->>API: GET detail(target_type, target_id)
    API->>PG: Read active POI or destination, incl. derived rating
    PG-->>API: Canonical fields or not found
    API->>MG: Latest 5 reviews by target, ordered by created_at
    MG-->>API: Review documents
    API-->>UI: Combined detail + recent reviews
```

MongoDB query: filter `target_type`, `target_id`, sort `created_at DESC, _id DESC`, limit 5; proposed index `{target_type: 1, target_id: 1, created_at: -1, _id: -1}`. If the target is logically deleted, suppress public detail and reviews. PostgreSQL rating summaries may temporarily lag MongoDB after writes.

### 5.2 W04 — semantic + geographic search (Qdrant + PostgreSQL)

1. UI accepts free-text intent and controlled category/center/radius inputs. Natural-language geographic parsing is **not claimed** to work universally.
2. Backend encodes user intent with `intfloat/multilingual-e5-small` (**384 dimensions**, query prefix `query: `).
3. Qdrant collection `poi_embeddings_v1` ranks vectors and filters proposed payload `category_id` (integer), `destination_id` (string/keyword), `location` (`{lat, lon}` geo point).
4. Backend fetches returned POIs **in one PostgreSQL batch**, excludes deleted POIs/parents, rechecks filters if stale projections matter, and preserves semantic rank.
5. Return authoritative names, descriptions, rating projections and coordinates from PostgreSQL, not from Qdrant payload alone.

**Alternative for evaluation:** filter POIs using PostGIS first, then restrict semantic ranking to candidate IDs. Compare correctness, complexity and performance under selective and broad radii. Geographic `W03` itself is implemented in PostGIS with a spatial GiST index.

### 5.3 W05 — personalized recommendations (PostgreSQL + MongoDB + Qdrant)

1. Concurrently fetch category preferences and favorited POI IDs from PostgreSQL **and** recent activity from MongoDB (e.g. via `asyncio.gather`).
2. Filter the activity to recent `poi_view` records; the indexed baseline uses `user_id + event_type + created_at`. `semantic_search` events are retained for history but do not feed the initial profile vector.
3. Retrieve available favorite/view POI vectors from Qdrant; build a **weighted, normalized mean** (initial weights: favorite 3, recent view 1, with repeated views capped/deduplicated).
4. Search for similar POIs in Qdrant; exclude existing favorites, filter inactive POIs on PostgreSQL hydration, and optionally constrain/boost preferred categories.
5. **Cold start:** no usable interaction vectors → recommend popular/highly rated POIs in preferred categories from PostgreSQL, using rating count as a confidence guard; no preferences → diverse popular POIs. This fallback is **not** presented as vector-personalized.

**Trade-off:** one centroid may blur multiple interests; we accept this simplicity for the PoC and can later search by interest cluster.

## 6. Writes, synchronization, and partial failures

### 6.1 One durable PostgreSQL job table

**Decision:** use a single PostgreSQL `background_jobs` table for embedding, rating and deletion jobs. The DDL and offline importer are implemented. The application worker is pending.

| Field | Purpose |
|---|---|
| `id UUID PRIMARY KEY` | Generated identity for each newly enqueued job |
| `job_type TEXT NOT NULL` | `UPSERT_POI_VECTOR`, `DELETE_POI_VECTOR`, `REFRESH_RATING`, `DELETE_USER` (extendable) |
| `target_type TEXT NOT NULL` | `poi`, `destination`, or `user` as relevant |
| `target_id UUID NOT NULL` | Canonical object identifier |
| `status TEXT NOT NULL` | `pending`, `processing`, `completed`, `failed` |
| `attempts INTEGER NOT NULL DEFAULT 0` | Retry counter |
| `available_at TIMESTAMPTZ NOT NULL` | Backoff / scheduling |
| `locked_at TIMESTAMPTZ NULL` | Recover abandoned `processing` jobs |
| `last_error TEXT NULL` | Diagnostic information |
| `created_at`, `updated_at TIMESTAMPTZ` | Auditing and backlog age |

Polling uses `(status, available_at, created_at)`. A partial unique index coalesces pending rows with equal `(job_type, target_type, target_id)`. Enqueue never reopens a processing or terminal row, and a new pending row can coexist with a processing row for the same target. Completion requires the exact claimed processing UUID. The importer acquires a transaction advisory lock for `tourism-job:<target_type>:<target_id>`, then claims, rereads canonical data and holds the lock through acknowledgment. Future workers must coordinate on that key across job types, including vector upserts and deletes, and prevent expired claim owners from writing late. After safe failure or abandonment recovery, retain the failed row and append a retry with bounded backoff or coalesce it with a pending successor. The cross-database writes remain eventually consistent and handlers must be idempotent.

**Vector synchronization:** do not introduce `payload_hash` and `synced_payload_hash` columns. The job itself records the need to project updated canonical content **and payload**. The worker always rereads the current PostgreSQL POI (and its category/destination) and constructs canonical text plus the category/destination/geo payload. It uses stable Qdrant point IDs, serializes execution per target, and does not allow an old job to overwrite a newer projection. Any existing `content_hash`, `synced_content_hash`, or `embedding_synced_at` fields in the earlier relational draft are **optional diagnostic fields, not the reliability mechanism**; remove reliance on them in the revised ERD, DDL, and `vector-model.md`. Reconciliation compares both content and payload with active PostgreSQL records and repairs drift, including category-label changes and lost jobs.

### 6.2 B01/B02/B04 — catalog changes and Qdrant projections

- PostgreSQL owns POI and destination records. Embedding input is versioned normalized `name + primary category label + description`, encoded with `intfloat/multilingual-e5-small`, `passage: ` prefix and pinned model revision.
- In **one PostgreSQL transaction**, change a POI (or mark it deleted) **and** insert an `UPSERT_POI_VECTOR` or `DELETE_POI_VECTOR` job. A change to category label or destination metadata that affects POI projections creates jobs for affected POIs too.
- A worker reads the **latest** canonical record and emits the latest Qdrant upsert or deletion. Payload includes `poi_id`, `category_id`, `destination_id`, and `location`; it must not be reconstructed from an obsolete job snapshot.
- Worker processing is serialized for the same POI; stable ID upserts handle repeated execution. Successful processing is marked `completed` only after Qdrant acknowledges it. Reconciliation also checks vectors that are missing or unexpectedly present.
- Catalog and detail queries immediately filter `deleted_at`; vector search results are hydrated/revalidated in PostgreSQL to prevent stale Qdrant data from exposing deleted entities.

### 6.3 W08/B03 — review writes and derived rating summaries

- Validate the current active user and active review target in PostgreSQL; authorize edits/deletes using MongoDB review `_id` and owner `user_id`. Anonymous reviews (`user_id: null`) cannot be edited by the former owner. The demo-user selector is not production authentication.
- Write the authoritative review in **MongoDB first**; then insert a PostgreSQL `REFRESH_RATING` job for `(target_type, target_id)`. Workers recompute the **full count/mean from MongoDB** and update PostgreSQL `rating_count`, `rating_average NUMERIC(3,2)`, and `ratings_updated_at`.
- If MongoDB write fails, do not report success and normally no job is produced. If MongoDB succeeds but PostgreSQL job insertion fails, the review remains valid while ratings are stale; **idempotency does not itself repair the missing job**. Periodic B06 reconciliation detects a discrepancy, enqueues refresh work, and fixes it. A spurious/duplicate job is harmless because recomputation is idempotent.
- Serialize rating refresh **per target** to prevent out-of-order overwrites; `ratings_updated_at` is monitoring metadata, not a concurrency guard. Full recomputation costs O(reviews per target) and may be expensive for highly reviewed POIs; coalesce jobs and benchmark this choice against incremental counters without claiming the latter are inherently incorrect.
- The API attempts rating refresh after the durable enqueue. A successful MongoDB write is reported even if enqueue or projection fails. The response exposes whether the summary is current, queued, or requires B06. An operator can run `scripts.reconcile --ratings-only --enqueue-repairs` followed by `scripts.refresh_ratings`. These commands use the same per-target claim and acknowledgment protocol.

### 6.4 B05 — deletion and anonymization policies

- **User deletion:** the backend first marks the user `deletion_pending` (or equivalent non-active state) and adds a `DELETE_USER` job in the **same PostgreSQL transaction**, preventing new user actions. The worker anonymizes MongoDB reviews (`user_id: null`), deletes identifiable activity events, removes PostgreSQL favorites/preferences, and finally physically removes the PostgreSQL user. Reviews remain publicly visible under “Deleted user” (no copied author name/email). Steps are rerunnable; jobs persist until verification succeeds. The email becomes reusable after physical deletion.
- **POI/destination deletion:** set `deleted_at TIMESTAMPTZ` in PostgreSQL, enqueue vector deletion in the same transaction, and hide attached reviews in public application reads without mass-deleting them. Destination deletion must also make descendant POIs invisible (check parent visibility and enqueue deletion for descendant vectors). Restore semantics are outside the baseline.

#### B05 sequence: interrupted user deletion is resumable

```mermaid
sequenceDiagram
    participant UI as Streamlit
    participant API as FastAPI
    participant PG as PostgreSQL
    participant WK as Background worker
    participant MG as MongoDB
    UI->>API: Request account deletion
    API->>PG: BEGIN; mark user deletion_pending; INSERT DELETE_USER job; COMMIT
    PG-->>API: Transaction committed
    API-->>UI: Deletion requested; account disabled
    WK->>PG: Claim DELETE_USER job
    WK->>MG: Anonymize reviews (user_id = null)
    MG-->>WK: Ack (safe to repeat)
    WK->>MG: Delete identifiable activity events
    MG-->>WK: Ack (safe to repeat)
    WK->>PG: Delete favorites/preferences; delete user
    PG-->>WK: Ack
    WK->>PG: Mark job completed
    Note over WK,PG: On failure, retry after backoff; no global rollback
```

A job row retains the deleted user's UUID for auditing/retry but should not contain their email or other unnecessary personal data. Access to job records is restricted.

### 6.5 Failure matrix and observability

| Failure | User-facing behavior | Recovery / signal |
|---|---|---|
| MongoDB unavailable during details | Catalog may load; show review section unavailable rather than zero reviews | Retry / error metrics |
| Qdrant unavailable | Basic catalog/PostGIS search available; semantic search fails or explicitly falls back | Retry / health check |
| Review saved but refresh job missing | Review visible; rating projection may be stale | B06 comparison detects mismatch and creates `REFRESH_RATING` |
| PostgreSQL changed but Qdrant stale | Canonical detail correct; semantic ranking/filter may lag | Durable job retries + B06 vector/payload comparison |
| Worker offline | Reads continue; background projections and deletions become stale | Monitor **oldest pending job age**, pending/failed count, and last successful processing |
| User deletion interrupted | Account remains disabled while incomplete | Resume `DELETE_USER` idempotently; verify all steps |

Define `oldest_pending_job_age = now() - MIN(created_at)` over uncompleted eligible jobs, and alert on unacceptable age. Also monitor failed and stuck `processing` jobs; a healthy API does not imply a healthy synchronization worker.

### 6.6 B06 — concrete consistency checks

The reconciliation script (`scripts/reconcile.py`) reads all three stores by default and can optionally enqueue vector upserts and rating refreshes:

1. **POI vectors:** compare active PostgreSQL POIs with Qdrant and validate the payload, vector shape and content/model fingerprint. Queue upserts for missing or stale points when requested. Points with a deleted or nonexistent POI are reported for review.
2. **Rating projections:** for each target (including destinations), compute MongoDB review count/mean, compare with PostgreSQL `rating_count` and `rating_average` (same rounding rule); enqueue `REFRESH_RATING` when different. Sampling is acceptable for quick checks; full scans are needed for comprehensive reconciliation.
3. **Deletion:** flag remaining identifiable MongoDB activity or reviews for missing or deletion-pending users, and flag pending accounts without an active `DELETE_USER` job. Public API visibility checks belong to the application milestone.
4. **Job health:** report pending, failed, and stale processing jobs and age of the oldest unfinished job.

Since a sampled audit can miss discrepancies, the full check is the correctness fallback after cross-database write failures. Repairs are idempotent and logged.

## 7. Query-driven indexes and Part II.B experiments

| Database | Real workload | Planned controlled comparison | Evidence |
|---|---|---|---|
| PostgreSQL + PostGIS | **W03** proximity/radius query | No applicable GiST spatial index vs GiST on POI `location` | `EXPLAIN (ANALYZE, BUFFERS)`, time, selectivity, radius/KNN variant |
| MongoDB | **W02** five newest reviews of a target | No supporting compound index vs `{target_type, target_id, created_at, _id}` | `explain("executionStats")`, examined docs/keys, median/p95 timings |
| Qdrant | **W04** semantic search with category/geo filters | Exact vector comparison vs approximate HNSW (and, if required, separately configured no-vector-index collection) | Query latency, top-k overlap/Recall@10, filter selectivity, indexing overhead |

For Qdrant, `exact=True` bypasses HNSW traversal on the same collection. The approximate request allows the filter planner to choose the search path. The scripts compare matched workloads and selective and broad inputs. The README documents the commands and distinguishes a small validation run from measurements on the benchmark dataset.

Other candidate indexes: PostgreSQL `(destination_id, category_id, id)` plus a category-only access path `(category_id, id)` for W01; `favorites(poi_id)` for target deletion; MongoDB target/date review index, partial author index for `user_id` of string type, one user/event/date compound activity index plus TTL on `created_at`; Qdrant keyword/integer/geo payload indexes for filter workload. Avoid indexing without workload justification because of write/storage cost.

## 8. Design alignment audit (target architecture)

The four earlier **architectural gaps are closed as design decisions**; the companion Markdown models now reflect this baseline. Executable DDL and workers still need to be implemented and validated. This does **not** claim implementation is finished.

| Check | Decision / required corresponding update |
|---|---|
| W01–W10 and B01–B06 | Keep references aligned with `workloads.md` |
| Destination → POI | 1:N; one `destination_id` FK per POI; destination deletion hides descendants |
| `deleted_at` on destinations and POIs | **Decided:** add nullable `TIMESTAMPTZ` fields to both tables and ERD |
| Cross-database durable jobs | **Decided:** one PostgreSQL `background_jobs` table for all retryable workflows |
| Qdrant payload-only drift | **Decided:** jobs reproject full current text + payload, and B06 checks payload/content; no additional payload-hash columns required |
| Review rating projection | MongoDB authoritative, PostgreSQL derived; serialize target refresh and reconcile lost jobs |
| User deletion | Disable user immediately; retryable anonymization / activity purge; then physically delete profile |
| Geographic hybrid search | Qdrant payload geo filters with PostgreSQL authoritative validation; compare PostGIS-first alternative |
| Experiment/data status | Dataset, worker, actual benchmarks, and DDL **not yet implemented** |

## 9. Week 9 discussion prompts

1. Is one destination and one primary category per POI sufficient, or do we need N:M relationships?
2. Is MongoDB's extra operational complexity justified by document-shaped review/activity workloads and chosen patterns?
3. Is Qdrant-first geo-filtered search preferable to PostGIS-first candidate filtering at our intended corpus size?
4. Is eventual consistency acceptable for ratings, vectors, metadata and deletion workflows? Which staleness is visible to users?
5. Does the unified PostgreSQL `background_jobs` table provide an appropriate reliability/complexity trade-off for this PoC?
6. Are partial author indexes, TTL activity retention and postponing Bucket/Subset patterns justified by W02/W05/W09?
7. Do the 20k POI / 500k review / 5M event assumptions produce representative index experiments? How will skew be generated?
8. Is the multilingual E5 baseline suitable for both Portuguese and English tourism content, and how will retrieval quality be evaluated?

## 10. Remaining artifacts before implementation

- Review the aligned `docs/modeling/relational-model.md`: its ERD now includes catalog `deleted_at`, user `status` (`active` / `deletion_pending`), and `background_jobs`. Validate constraints, worker leases, per-target serialization and polling indexes before implementing DDL.
- Validate the aligned `docs/modeling/workloads.md`, `mongodb-model.md`, and `vector-model.md`: all use the **single job table**, lost-review-job reconciliation and full payload re-projection. The shared embedding baseline is multilingual E5 small; implementation and bilingual quality evaluation remain pending.
- Produce `database/relational/schema.sql`, MongoDB collection validators and indexes, Qdrant collection setup and ingestion scripts.
- Provide `docker-compose.yml`, pinned Python dependencies, dataset sources/licenses, and deterministic synthetic generators with a **fixed seed** (document size, sampling and timestamp window to respect MongoDB TTL). Prepare reproducible database initialization/import scripts.
- Implement actual features and three reproducible indexing benchmarks, with measured evidence for Part II.B. Feature-linked examples are W03 (PostGIS), W02 (MongoDB reviews), and W04 (Qdrant semantic search).
- Prepare `docs/ai-usage.md`, declaring AI assistance as required by the project specification.
- Final submission deadline from project brief: **8 December 2026, 23:59**; oral presentation during teaching weeks 13–14.

## References

- TABDD Project — *Polyglot Persistence Project: Smart Tourism Platform*, Parts I and II.
- TABDD T06 — *Data Modeling and Schema Design Patterns*: Entities → Workloads → Relationships → Patterns, query-driven embedding/referencing and trade-offs.
- TABDD T07 — *Polyglot Persistence and Modelation*: Application-Coordinated architecture; integration, data ownership, consistency, complexity and partial failure.
- Project documents listed in the heading above; these are proposals, not proof of a finished implementation.
