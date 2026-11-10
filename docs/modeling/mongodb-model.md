# Smart Tourism Platform — MongoDB Document Model

**Status:** proposed design for the Week 9 discussion, not an implemented schema.  
**Related documents:** `docs/modeling/workloads.md`, `docs/modeling/relational-model.md`, `docs/architecture/system-architecture.md`

**Database:** MongoDB (reviews and activity events).

## 1. Purpose and ownership

MongoDB is the **authoritative store for review content and activity events**. PostgreSQL remains authoritative for `users`, `destinations`, and `points_of_interest` (POIs), as well as *derived* rating summaries. Qdrant stores embeddings derived from PostgreSQL tourist content.

This model follows T06: **entities → workloads → relationships → schema design patterns**. We choose structures based on actual queries, not because every pattern must appear in the project. The Python backend coordinates cross-database operations according to T07's **Application-Coordinated Polyglot Persistence** approach.

## 2. Entities, scale and workloads

All volumes and rates are **hypotheses for design/benchmarking**, not observed traffic.

| Collection | Estimated documents | Writes | Critical reads |
|---|---:|---|---|
| `reviews` | 500,000 | W08: ~2,000 review operations/day | W02: most recent reviews for a POI or destination; B03: aggregate rating statistics |
| `activity_events` | 5,000,000 | W09: ~100,000 new events/day | W05: recent relevant actions by user, in time order |

At 100,000 new events/day, five million activity events correspond to **~50 days** of accumulated events without deletions. A synthetic historical dataset is appropriate for load and index experiments. W02's 100,000 requests/day refer to the **combined application detail operation**, not necessarily 100,000 independent MongoDB requests. Target p95 latency is measured end-to-end; database query time is a component of it.

Additional operations: anonymize reviews and remove identifiable events on account deletion (B05); hide reviews associated with logically deleted POIs/destinations; ensure review edits/deletions update rating summaries (B03). The initial retention policy is **12 months for activity events**; older events are automatically expired, while the 5-million-event benchmark dataset is loaded independently for reproducible performance tests.

## 3. Collection: `reviews`

### 3.1 Sample document

```json
{
  "_id": "661bcb12d7832b5d28f4a501",
  "user_id": "d7b80b5a-8138-4d05-9813-3402e08d831a",
  "target_type": "poi",
  "target_id": "25c9471e-5a3f-46c4-9ee8-b560cb90c786",
  "rating": 5,
  "comment": "Excelente museu, boa visita guiada.",
  "language": "pt",
  "created_at": "2026-11-05T11:30:00Z",
  "updated_at": "2026-11-05T11:30:00Z"
}
```

These timestamps represent MongoDB `Date` values in practice, and `_id` should normally be an `ObjectId` (the sample uses its textual representation for readability). UUID references may be stored as canonical UUID strings consistently across systems for PoC simplicity. Never mix string and binary UUID representations in a query.

- `target_type` is **`poi`** or **`destination`**; `target_id` references the corresponding PostgreSQL table.
- `user_id` references a PostgreSQL user and becomes **`null`** when the author is anonymized.
- `rating` is an integer in **[1, 5]**; `comment` is free text; `language` is optional.
- `created_at` is immutable; `updated_at` changes on edits.
- A deleted author's name is displayed in the application as **“Deleted user”**; no original name/email is copied into the document.

The application verifies that the target and user exist and are active. For W08 updates/deletions, the backend retrieves the review by `_id` (covered by MongoDB's default `_id` index) and **authorizes the operation only when `review.user_id` equals the current authenticated/selected active user ID**. A review with `user_id: null` has been anonymized and cannot be edited or deleted by a former author; any administrative moderation is a separately authorized operation. The demo user selector used by the PoC is **not secure authentication** and must not be exposed as a real multiuser service. MongoDB does **not** enforce foreign keys to PostgreSQL.

**Schema validation decision:** configure a MongoDB `$jsonSchema` collection validator in the implementation. Require `target_type` to be either `poi` or `destination`, `rating` to be an integer from 1 through 5, and required reference and date fields to have consistent BSON types. Allow `user_id` to be a string or `null` for anonymized reviews; the backend validates ownership and foreign references.

**Review uniqueness:** allow multiple reviews by the same user for the same target in the initial PoC (no unique index on `user_id + target`). If the product rule becomes “one review per user per target”, use an appropriate compound unique index for **non-anonymized** reviews and define how anonymization interacts with it; do not add such an index silently.

### 3.2 Critical queries and indexes

**W02: latest reviews of a POI or destination**

```javascript
db.reviews.find(
  { target_type: "poi", target_id: "25c9471e-5a3f-46c4-9ee8-b560cb90c786" },
  { rating: 1, comment: 1, user_id: 1, language: 1, created_at: 1 }
).sort({ created_at: -1, _id: -1 }).limit(5)
```

**Candidate supporting index:**

```javascript
db.reviews.createIndex(
  { target_type: 1, target_id: 1, created_at: -1, _id: -1 },
  { name: "reviews_by_target_recent" }
)
```

`_id` is included for deterministic pagination when timestamps tie. Prefer keyset pagination for large result sets using `(created_at, _id)` instead of high `skip` offsets.

**B03: recompute statistics for a target**

```javascript
db.reviews.aggregate([
  { $match: { target_type: "poi", target_id: "25c9471e-5a3f-46c4-9ee8-b560cb90c786" } },
  { $group: { _id: null, rating_count: { $sum: 1 }, rating_average: { $avg: "$rating" } } }
])
```

The same target-leading index can reduce how many review documents are examined before aggregation. Measure on representative data. Indexes do not eliminate the cost of aggregating all matching reviews.

**Account deletion:** index `user_id` for finding reviews to anonymize:

```javascript
db.reviews.createIndex(
  { user_id: 1 },
  {
    name: "reviews_by_author_active",
    partialFilterExpression: { user_id: { $type: "string" } }
  }
)
```

This **partial index** excludes anonymized reviews (`user_id: null`) and is intended for author-specific lookups/updates in B05; corresponding queries should include a string `user_id` predicate to qualify for the index. A query over all anonymous reviews is deliberately not optimized by it. W08 review edits/deletions use the built-in `_id` index plus the explicit ownership check above. B03 needs no separate `rating` index: the target-leading index narrows the documents, but aggregation still processes each matching review. Recomputing the full average was preferred over `$inc`-based counters to avoid update/delete drift, at the cost of O(reviews for target) work; very popular targets require benchmarking and potentially scheduled/coalesced refreshes. Additional indexes increase storage and write cost.

## 4. Collection: `activity_events`

### 4.1 Polymorphic event representation

Each interaction is initially **one document**. Event types have a common envelope and genuinely different fields in `details`, justifying consideration of T06's **Polymorphic Pattern**.

**POI view**

```json
{
  "_id": "661bcb12d7832b5d28f4a502",
  "user_id": "d7b80b5a-8138-4d05-9813-3402e08d831a",
  "event_type": "poi_view",
  "poi_id": "25c9471e-5a3f-46c4-9ee8-b560cb90c786",
  "created_at": "2026-11-05T11:35:00Z",
  "details": { "source": "search", "view_duration_s": 42 }
}
```

**Natural language search**

```json
{
  "_id": "661bcb12d7832b5d28f4a503",
  "user_id": "d7b80b5a-8138-4d05-9813-3402e08d831a",
  "event_type": "semantic_search",
  "created_at": "2026-11-05T11:40:00Z",
  "details": { "query_text": "museus tranquilos no Porto", "result_count": 14 }
}
```

`_id` and dates are displayed textually; use `ObjectId` and BSON `Date` in MongoDB. `poi_id` is present only for events tied to a POI. Other event types (e.g. favorite added, recommendation clicked) can introduce different `details` fields when necessary. Do not store passwords or sensitive profile data in activity events.

### 4.2 Critical reads and index

W05 uses **PostgreSQL favorites and preferences**, together with **MongoDB `poi_view` activity events**, to construct the initial user-interest profile. The `semantic_search` events are stored for activity history and diagnostics, but their raw query text is **not** used directly to build the recommendation vector in the initial PoC; this avoids mixing text-query embedding generation with POI vectors without an explicit weighting policy. The vector-model document will define weighted aggregation of favorite/recently viewed POI embeddings and a cold-start fallback.

W05 reads recent POI views per user to personalize recommendations:

```javascript
db.activity_events.find(
  { user_id: "d7b80b5a-8138-4d05-9813-3402e08d831a", event_type: "poi_view" },
  { poi_id: 1, created_at: 1 }
).sort({ created_at: -1 }).limit(30)
```

**Candidate index:**

```javascript
db.activity_events.createIndex(
  { user_id: 1, event_type: 1, created_at: -1 },
  { name: "events_by_user_type_recent" }
)
```

This is the **only compound user-activity index in the baseline**: it directly serves W05's filtered `poi_view` query and its `user_id` prefix supports B05 deletion by author. We do **not** add `{ user_id: 1, created_at: -1 }` without a demonstrated query, as every additional index increases W09 write cost. To enforce the 12-month retention policy, add a separate single-field TTL index on `created_at` (expiry is asynchronous, not guaranteed exactly at the deadline):

```javascript
db.activity_events.createIndex(
  { created_at: 1 },
  { name: "events_retention_12_months", expireAfterSeconds: 31536000 }
)
```

TTL is treated as a **retention index, not a second query-optimization index**. Store `created_at` as a BSON `Date`; the 31,536,000-second duration represents 365 days (the approximate 12-month policy). A generated 5-million-event benchmark dataset must use dates within the retention window or temporarily disable TTL for the isolated benchmark database; otherwise MongoDB would delete the oldest test events.

## 5. Relationships: referencing vs embedding

| Relationship / content | Decision | Why |
|---|---|---|
| Review → user | Reference via stable `user_id` | User profile is canonical in PostgreSQL; no duplicated mutable names/emails |
| Review → destination or POI | Reference via `target_type` + `target_id` | Targets are relational and reviews grow without bound |
| Event → user / POI | Reference via `user_id` / optional `poi_id` | Activity growth does not inflate user/POI records |
| Event-specific metadata | Embed bounded `details` subdocument | Read with its event; varies by event type |

**Do not** embed all reviews in the destination/POI or all events in a user document. Those arrays would grow without bound. Cross-database relationships are checked by the backend, not MongoDB FKs. No `$lookup` across MongoDB and PostgreSQL is available; the application performs separate reads and combines results by IDs.

## 6. Pattern assessment from T06

| Pattern | Decision | Rationale and trade-off |
|---|---|---|
| Referencing | **Use** | Scalable review/event ownership; application must validate cross-DB IDs |
| Embedding | **Use only for bounded event `details`** | Event data is read together, without unbounded nested arrays |
| Polymorphic | **Use if event variants retain different attributes** | Common envelope + event-specific fields; not justified if all events become identical |
| Computed | **Use as cross-DB derived projection** | MongoDB review aggregation feeds PostgreSQL `rating_count`/`rating_average`; not a MongoDB computed field |
| Subset | **Do not implement in the baseline** | W02 already uses a target/date index plus `limit(5)`; if benchmarks demonstrate a material need, assess a **MongoDB-managed bounded recent-reviews projection** with explicit invalidation on edits/deletions. Until then there is no subset cache or separate owner |
| Bucket | **Defer and benchmark** | Five million events motivate investigation, but bucketing complicates updates, deletion and indexing; baseline stays one event/document |
| Extended Reference | **Do not use initially** | Avoid duplicating author display names or emails into reviews and complicating anonymization |

The intent is to show a justified *selection* of schema patterns, not to collect pattern names for their own sake.

## 7. Cross-database consistency and failure handling (T07)

### 7.1 Creating/editing/deleting a review (W08, B03)

1. Validate user and target against PostgreSQL, including nondeleted state.
2. Write the authoritative review to MongoDB.
3. Insert a `REFRESH_RATING` job for `(target_type, target_id)` into the single PostgreSQL `background_jobs` table. No separate rating queue is used.
4. **Recompute the complete aggregate** of ratings for the affected target from MongoDB (chosen baseline instead of incremental `$inc`); use count = 0 and average = `NULL` when there are no reviews. Recalculation can be expensive for highly reviewed POIs, so multiple refresh requests may be coalesced and this trade-off will be benchmarked.
5. Under **per-target serialization** (or a version guard), update the derived PostgreSQL counters and rounded average (`NUMERIC(3,2)`, two decimal places).
6. Mark the job completed only after the relational summary update succeeds. Retry processing failures with bounded backoff and recover abandoned processing leases; retain failures for intervention.

This is **eventual consistency**, not a cross-database transaction. `ratings_updated_at` is monitoring metadata, *not* sufficient to prevent out-of-order writes. The persistent `background_jobs` entry survives process crashes; an in-memory callback is insufficient. However, the MongoDB review write and PostgreSQL job insertion are **not atomic**: if the review succeeds and job insertion fails, the review remains authoritative and valid while ratings may be stale. B06 must compare MongoDB count/mean (including zero-review targets) with PostgreSQL and enqueue missing `REFRESH_RATING` work. Idempotency alone cannot recover a job that was never created. Workers serialize refreshes per target, coalesce duplicates when appropriate and monitor pending/failed/stuck jobs and oldest unfinished job age.

### 7.2 Deleting a user (B05)

First atomically mark the PostgreSQL user `deletion_pending` and insert `DELETE_USER` into `background_jobs`. Reject new actions by that user. The worker keeps published reviews but anonymizes authors (`user_id: null`, UI renders “Deleted user”), removes identifiable activity events, then removes relational favorites/preferences and finally the user record. Verify each step and mark the job completed only after success; steps are rerunnable and interrupted processing resumes through retries/recovered leases.

Do not copy author names/emails into MongoDB. The job retains only the stable target UUID and necessary operational metadata, not unnecessary personal data, and has no FK that would prevent physical user deletion. Account deletion is not atomic across databases; B06 audits unfinished deletions and remaining identifying references. In-flight writes must be accounted for by implementation concurrency checks and reconciliation.

### 7.3 Deleting a POI or destination

**Baseline policy: logical deletion in PostgreSQL** (`deleted_at`), not physical removal. The application excludes deleted destinations/POIs from search results, detail pages and recommendation results, and **hides their MongoDB reviews** without deleting review documents. Reviews remain available for administrative reconciliation; ordinary users cannot create or edit reviews for deleted targets. When a destination is deleted, its associated POIs must also be excluded from public reads (either propagated logical deletion or an explicit parent-state filter). In the same PostgreSQL transaction as logical deletion, enqueue `DELETE_POI_VECTOR` jobs in `background_jobs`, including descendant POIs when deleting a destination; failed steps are retried and reconciled. This avoids mass MongoDB deletions while retaining historical data. Any later physical purge would require an additional explicit policy.

## 8. Indexing experiment for Part II.B

**Scenario:** W02, retrieve the five most recent reviews for an existing POI/destination.

1. Load a representative synthetic `reviews` dataset (~500,000 documents across many targets), with reproducible generation and realistic skew.
2. Measure the query *before* creating the supporting compound index; record `explain("executionStats")`, examined documents, winning plan and latency.
3. Create `{ target_type: 1, target_id: 1, created_at: -1, _id: -1 }`.
4. Repeat the same parameterized query under comparable conditions, with warm-up and multiple repetitions; record median and p95.
5. Explain changes in `COLLSCAN`/`IXSCAN`, `totalDocsExamined`, `totalKeysExamined`, latency and index maintenance/space overhead.
6. Include a contrast query or selectivity setting where the index offers little benefit, if feasible.

This is a **real implemented functionality** (W02), as the project specification requires. Do not present assumed speedups as measured evidence.

## 9. Decisions for the Week 9 discussion

1. Are reviews unrestricted per author/target, or one review per author and target?
2. Will queries primarily request the latest 5 reviews, or also paginate historical reviews?
3. Which activity event variants and per-type fields are genuinely useful for recommendations?
4. Do measured reads/writes justify event bucketing or cached review subsets?
5. Validate the chosen `background_jobs` worker parameters, per-target serialization and B06 detection of reviews whose refresh job was never created.
6. Does the 12-month event retention policy match the desired analysis horizon and user expectations?
7. Do benchmark results justify a different review-summary refresh strategy for exceptionally popular targets?
8. How will the synthetic dataset model per-target review skew and event frequency?

## 10. Related documents and remaining deliverables

- `docs/modeling/vector-model.md`: Qdrant schema, embedding model, payload, hybrid geo filtering, and vector index comparison.
- `docs/architecture/system-architecture.md`: service/module boundaries and cross-database flows.
- `database/nosql/indexes.js`: executable indexes after validation.
- `docs/ai-usage.md`: declare responsible AI use, as required by the project specification.

## References

- TABDD T06 — *Data Modeling and Schema Design Patterns*: requirements/workloads, referencing versus embedding, and schema design patterns.
- TABDD T07 — *Polyglot Persistence and Modelation*: application-coordinated architecture, redundancy, consistency and operational trade-offs.
- TABDD — *Smart Tourism Platform project specification*: Part I modeling/architecture and Part II.B representative indexing experiments.
