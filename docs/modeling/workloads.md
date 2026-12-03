# Smart Tourism Platform — Workload Analysis

**Architecture baseline:** `docs/architecture/system-architecture.md`; mechanisms below are design decisions, not implemented or benchmarked results.

## 1. Purpose

This document identifies the estimated data volumes, access patterns, read/write operations, and preliminary performance targets of the Smart Tourism Platform.

The approach follows the methodology presented in TABDD T06 (Data Modeling and Schema Design Patterns): entities → workloads → relationships and data modeling → patterns. The proposed architecture follows the Application-Coordinated Polyglot Persistence approach discussed in TABDD T07.

All figures below are design assumptions, not measurements or verified dataset counts. They will be revisited after collecting/generating data and conducting experiments.

## 2. Dataset Assumptions

| Entity / data type | Estimated volume |
| --- | --- |
| Destinations | 300 |
| Points of Interest (POIs) | 20,000 |
| Registered users | 50,000 |
| Reviews | 500,000 |
| Activity events | 5,000,000 |
| POI embeddings | 20,000 |

The geographic scope is initially Portugal. The dataset may combine publicly available POI information with synthetic user profiles, reviews, and activity events.

At an assumed 100,000 new activity events per day, a collection of 5 million events corresponds to approximately 50 days of accumulation, assuming no removals and a constant event rate. Synthetic activity generation is therefore a practical way to reproduce this historical volume without waiting for real traffic. The figure is a capacity and benchmarking scenario, not an assertion about expected real adoption.

### 2.1 Data characteristics

- Structured: users, destinations, POIs, preferences, favorites, derived rating statistics.
- Semi-structured: reviews and heterogeneous activity events.
- Geographic: POI coordinates and radius-based filtering.
- Textual: multilingual POI descriptions and user reviews (Portuguese and English).
- Vector: embeddings computed from POI content.

### 2.2 Preliminary domain relationships

- A Destination groups POIs; the initial proposal is Destination 1:N PointOfInterest, where each POI belongs to exactly one destination through destination_id (foreign key in PostgreSQL).
- Users can favorite many POIs and POIs can be favorited by many users (N:M, via favorites).
- Preferences are initially modeled as user-to-category relations in PostgreSQL; the category taxonomy and final cardinality will be settled in the ERD.
- A Review targets either a destination or a POI. MongoDB stores target_type and target_id; the Python backend checks that the referenced relational entity exists.

To confirm during ERD design: whether any POI should be associated with multiple destinations and whether destination-level reviews need different rules from POI reviews. The one-destination-per-POI rule above is a proposal, not yet an approved constraint.

## 3. Expected Workloads

Discovery and review consultation are expected to be read-heavy; activity logging is a comparatively high-volume write workload. Frequencies describe hypothetical application operations, not distinct people or sessions.

### 3.1 Interactive operations

| ID | Type | Operation | Database(s) | Estimated operations/day | Target p95 latency |
| --- | --- | --- | --- | --- | --- |
| W01 | READ | List POIs with filters and pagination | PostgreSQL | 30,000 | 200 ms |
| W02 | READ | Retrieve POI/destination details and recent reviews | PostgreSQL + MongoDB | 100,000 | 350 ms |
| W03 | READ | Search POIs within a geographic radius | PostgreSQL / PostGIS | 20,000 | 300 ms |
| W04 | READ | Hybrid semantic search with category and geographic filters | Qdrant + PostgreSQL | 10,000 | 500 ms |
| W05 | READ | Generate personalized recommendations | PostgreSQL + MongoDB + Qdrant | 5,000 | 700 ms |
| W06 | READ/WRITE | List, save and remove favourite destinations | PostgreSQL | 8,000 | 200 ms |
| W07 | READ/WRITE | Retrieve and update preferences | PostgreSQL | 2,000 | 200 ms |
| W08 | READ/WRITE | Create, edit, or delete a review | MongoDB + PostgreSQL (derived statistics) | 2,000 | 400 ms |
| W09 | READ/WRITE | Read the user's paginated activity history and record POI views | MongoDB + PostgreSQL user/POI validation | 100,000 writes | 150 ms write target |
| W10 | READ/WRITE | Create, retrieve, or edit a user profile | PostgreSQL | 1,000 | 250 ms |

The p95 targets refer to end-to-end application request latency under a defined local test configuration, not to single-query execution time and not to results already achieved. For provisional capacity planning, a 10:1 peak-to-average load ratio is assumed; benchmark traffic profiles must still be specified.

### 3.2 Background and maintenance operations

| ID | Operation | Database(s) | Planned execution |
| --- | --- | --- | --- |
| B01 | Import and update tourist information | PostgreSQL | Initial and periodic batches |
| B02 | Generate and persist POI embeddings | PostgreSQL + Qdrant | Initial bulk load through resumable `UPSERT_POI_VECTOR` work |
| B03 | Recompute rating count and average after review changes | MongoDB → PostgreSQL | `REFRESH_RATING` jobs; full aggregation serialized per target |
| B04 | Synchronize POI text, category, destination, and coordinates | PostgreSQL → Qdrant | `UPSERT_POI_VECTOR` / `DELETE_POI_VECTOR`; latest text and payload |
| B05 | Delete/anonymize account-related information | PostgreSQL + MongoDB | Atomically disable user and enqueue resumable `DELETE_USER` |
| B06 | Reconcile vectors, ratings, deletions and job health | PostgreSQL + MongoDB + Qdrant | Periodic comparisons; enqueue missing repair work in `background_jobs` |

All retryable workflows share one PostgreSQL `background_jobs` table. Each new job has its own UUID. Enqueue coalesces only matching pending work, so a change arriving during processing can leave a newer pending job. Handlers serialize by target, reread current data and acknowledge only their claimed UUID. A retry preserves the failed attempt and can coalesce with a pending successor. The future worker still needs lease recovery and bounded retry limits. B06 compares vector IDs, content and payload, rating projections and deletion outcomes. It reports pending, failed and stuck jobs and the age of the oldest unfinished job. Full reconciliation is the fallback after cross-database failures.

## 4. Critical Access Patterns

### 4.1 POI and destination details (W02)

Given a POI or destination ID, retrieve its name, description, type/category, location (where relevant), rating summary, and the most recent reviews. PostgreSQL supplies canonical tourist metadata and the derived rating summary; MongoDB supplies paginated review documents ordered by creation time.

The initial MongoDB design uses an index on (target_type, target_id, created_at, _id) (descending creation date and ID for deterministic pagination). Reading only the latest N reviews should be evaluated first. A Subset Pattern is not part of the baseline architecture: a separate cached subset in MongoDB or the application layer would be considered only if benchmarks show the indexed query is insufficient. If adopted, its storage owner, invalidation process, and consistency policy must be documented.

### 4.2 Geographic search (W03)

Search POIs within radius r of a given coordinate, optionally constrained by category. The baseline implementation uses PostgreSQL + PostGIS, with a spatial index considered for comparison against a query without an applicable spatial index. Results are paginated.

### 4.3 Semantic and geographic search (W04)

Natural-language queries are embedded and searched in Qdrant. Results are resolved to canonical POIs in PostgreSQL.

Proposed hybrid-search strategy: Qdrant stores a derived copy of POI category, destination ID, and coordinates as payload metadata, enabling semantic similarity combined with category and geo filters. PostgreSQL remains the authority for these fields and supplies final details. This reduces the need to transfer large geographic candidate sets between databases, at the cost of duplicated metadata and synchronization obligations.

The alternative to discuss in week 9 is PostGIS filtering first, followed by semantic ranking of candidate POI IDs in Qdrant. The team should compare its complexity and practical performance with the payload-filter approach before finalizing the design. Example: “traditional restaurants near the historic centre.”

### 4.4 Content-based personalized recommendations (W05)

The initial strategy does not require training a collaborative-filtering model.

1. Load user preferences and favorite POI IDs from PostgreSQL concurrently with the independent MongoDB read, using async-capable drivers (e.g. `asyncio.gather`).
2. Load a bounded set of recent `poi_view` events from MongoDB; raw semantic-search query text does not feed the initial recommendation vector.
3. Retrieve or look up the embeddings of the relevant POIs in Qdrant.
4. Build a user-interest vector as a weighted mean of those embeddings; favorites receive a higher weight than recent views. Normalize the vector if appropriate for the selected similarity metric.
5. Search Qdrant for similar POIs, exclude already-favorited items if required, and retrieve authoritative POI information from PostgreSQL.

Cold start: for users with no relevant interactions, use their explicitly selected categories/preferences; if these are also absent, fall back to popular/highly rated POIs using PostgreSQL’s rating summary, optionally diversified by category/destination. These are proposed algorithms to implement and assess, not validated recommendation-quality results.

### 4.5 Reviews and rating statistics (W08 / B03)

Store reviews as independent MongoDB documents, not as an ever-growing array within a parent document. Each includes user_id, target_type, target_id, rating, comment, created_at, and updated_at.

Chosen baseline for derived ratings: after a review is created, modified, or deleted in MongoDB, insert a PostgreSQL `REFRESH_RATING` job. The worker will recompute the affected target's rating_count and rating_average from the authoritative MongoDB review collection (aggregation) and then update the summary stored in PostgreSQL. This is simpler to reason about for edits/deletions than maintaining an incremental counter and sum across databases. The cost is additional aggregation work, so appropriate MongoDB indexing and performance measurements are necessary. Per-target serialized refreshes prevent stale results overwriting newer ones. If MongoDB succeeds but PostgreSQL job insertion fails, B06 must compare actual count/mean with stored summaries and enqueue repair. A persistent job does not make these two writes atomic.

This is an eventually consistent projection. It is not an ACID transaction across MongoDB and PostgreSQL. If recomputation proves too expensive at scale, an incremental approach can be evaluated as an explicit later optimization.

### 4.6 Account deletion and public reviews (B05)

Chosen baseline policy: atomically mark the PostgreSQL user `deletion_pending` and insert `DELETE_USER` in `background_jobs`, blocking new user actions. The resumable worker anonymizes public MongoDB reviews (`user_id: null`; UI renders “Deleted user”), removes identifiable activity, removes favorites/preferences and finally physically deletes the profile. Retries and B06 verification cover partial failures; do not duplicate the author display name in review documents.

Do not use the Extended Reference Pattern to copy mutable names/emails into reviews in the initial implementation. This reduces the work needed to anonymize data after account deletion. A user display name, if required for presentation, can be resolved by the application while the user exists; the deleted-user label is rendered for anonymized records.

This is a project design policy; any real deployment would need a separate privacy/legal review.

## 5. Preliminary Modeling and Indexing Implications

### 5.1 PostgreSQL

- Canonical owners of users, destinations, POIs, favorites, preferences, and derived rating summaries.
- `background_jobs` is the single durable queue for vector projection, rating refresh and user deletion. Catalog `deleted_at` fields and user `status` govern visibility and account disabling.
- points_of_interest.destination_id is provisionally a foreign key to destinations.id (one destination per POI).
- Candidate indexes: foreign-key paths, category/destination filters, and PostGIS spatial indexes.
- Index effectiveness must be analyzed using realistic query plans and execution times.

### 5.2 MongoDB

- Referencing for reviews via user_id and polymorphic target_type + target_id identifiers; no foreign-key enforcement across systems.
- Polymorphic Pattern for activity events only if event types contain genuinely different attributes (e.g. search events versus POI-view events).
- Computed Pattern / computed projection: rating statistics are stored in PostgreSQL, but computed from MongoDB reviews. This is an application-level cross-database projection, not an embedded MongoDB computed field.
- Subset Pattern: deferred; the baseline is paginated recent-review queries with an index.
- Bucket Pattern: a possible optimization for the 5-million-event workload, not a default. Start with individual event documents; test whether time-based bucketing helps targeted queries without making writes/deletions unnecessarily complex.
- Extended Reference Pattern: not selected initially, to avoid duplicated author identifiers/display names and their update/anonymization costs.
- Indexes: reviews(target_type, target_id, created_at DESC, _id DESC), a partial review-author index, and activity_events(user_id, event_type, created_at DESC) for W05. W09 history uses activity_events(user_id, created_at DESC, _id DESC). A separate single-field TTL index applies 365-day activity retention.

### 5.3 Qdrant

- Stores POI embedding vectors and derived payload fields needed for filters.
- Proposed initial multilingual model: intfloat/multilingual-e5-small (384-dimensional embeddings), suitable as a baseline for Portuguese and English descriptions/searches. Validate its effectiveness on representative bilingual queries before fixing the final collection schema; the same pinned model must be applied consistently with `passage: ` for indexed POI text and `query: ` for searches, as specified in `vector-model.md`.
- Assess vector distance/similarity configuration, HNSW versus exact search, payload filtering, latency, and result quality.
- Coordinate and category payload changes require idempotent upserts/synchronization from PostgreSQL.

## 6. Ownership, Consistency, and Failure Handling

- PostgreSQL: source of truth for user profiles, destinations, POIs, preferences, and favorites.
- MongoDB: source of truth for review content and activity events.
- Qdrant: derived searchable vector representation of POI content and filterable metadata.
- Shared stable IDs are coordinated by the Python backend; no distributed ACID transaction is assumed.

### 6.1 POI changes and deletion

When POI text, category, destination or coordinates change, commit the PostgreSQL canonical edit and `UPSERT_POI_VECTOR` job in the same transaction. Category-label or parent changes enqueue affected POIs. The worker serializes by POI, rereads current canonical text and full payload, writes Qdrant using the stable POI ID and marks completion only after acknowledgement. B06 detects missing vectors, payload-only drift, content/model mismatch and orphan points; no extra relational payload-hash columns or separate embedding queue are required.

For POI/destination deletion, atomically set `deleted_at` and enqueue vector deletion. A deleted destination also hides its descendant POIs and schedules their vector removal. Public catalog/detail/recommendation reads require active POI and parent; MongoDB reviews stay stored but are hidden for deleted targets. Restores and physical catalog purge are outside the baseline. Favorites of hidden POIs are excluded from public reads.

### 6.2 Review changes

MongoDB receives the authoritative review write, then PostgreSQL receives `REFRESH_RATING` in `background_jobs`. The worker fully aggregates the affected target, rounds and updates the relational summary under per-target serialization. The UI may temporarily show older averages. If job insertion fails after the review succeeds, B06 compares actual aggregates, including zero-review cases, and creates repair work; retries of existing jobs alone cannot fix the missing entry.

### 6.3 User deletion

In one PostgreSQL transaction, mark the user `deletion_pending` and create `DELETE_USER`. The worker anonymizes public reviews, removes identifiable activity and relational dependents, then physically deletes the account. Steps are resumable and verified before job completion; B06 audits deletion outcomes and unfinished jobs. Public reviews display “Deleted user,” without a live user reference.

### 6.4 Reproducibility and monitoring

Propose Docker Compose with pinned dependencies and deterministic imports/synthetic generators using a fixed seed. Record dataset sources, sizes, skew and timestamp windows (including the activity TTL constraint). Monitor pending/failed/stuck jobs, last successful processing and oldest unfinished job age. Dataset loading, workers, reconciliation scripts and performance experiments remain to be implemented.

## 7. Indexing and Performance Evaluation (Part II.B)

The three scenarios must represent real application functionalities, not artificial queries disconnected from user needs:

| Persistence system | Representative workload | Planned comparison |
| --- | --- | --- |
| PostgreSQL / PostGIS | W03: radius-based POI search | Query without applicable spatial index vs. with spatial index |
| MongoDB | W02: recent reviews for a POI or destination | No supporting compound index vs. supporting compound index |
| Qdrant | W04: semantic similarity with filters | Exact vector search vs. indexed approximate nearest-neighbor search, where supported |

For each scenario, document the original query and indexing configuration, index creation, data size, execution time and/or query plan, and why the index helps or has limited effect. For Qdrant, include any recall/quality trade-off caused by approximate search; exact search is a useful baseline but is not always literally an “index disabled” configuration.

Test multiple representative inputs/selectivities when possible and report repeated measurements rather than a single timing. Record the testing environment and distinguish database query execution time from the end-to-end request-latency targets listed earlier.

## 8. Open Design Decisions for Week 9

1. Confirm the ERD cardinality Destination 1:N POI and whether a POI can belong to multiple destinations.
2. Confirm destination-level versus POI-level review constraints and shared target IDs/types.
3. Select the final category taxonomy and relational representation of user preferences.
4. Compare Qdrant payload geographic filtering with PostGIS-first candidate filtering for W04.
5. Validate the selected multilingual embedding model with Portuguese/English examples before creating the final Qdrant schema.
6. Determine event schema variants and whether Polymorphic/Bucket patterns provide measured benefits.
7. Validate per-target serialization, retry/lease parameters and reconciliation scheduling for the chosen single `background_jobs` queue.
8. Validate the chosen logical catalog deletion policy: retained reviews are hidden through target/parent visibility checks; restore and physical purge are outside the baseline.
9. Finalize dataset sources, synthetic-generation rules, benchmark environment, and load profiles.

## 9. References

- TABDD — T06: Data Modeling and Schema Design Patterns.
- TABDD — T07: Polyglot Persistence and Modelation.
- TABDD — Smart Tourism Platform / Polyglot Persistence Project specification.
