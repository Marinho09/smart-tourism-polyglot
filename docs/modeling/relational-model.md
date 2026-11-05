# Smart Tourism Platform — Relational Data Model (PostgreSQL)

**Status:** proposed design for the Week 9 architecture discussion.  
**Related document:** `docs/modeling/workloads.md`  
**Database:** PostgreSQL with PostGIS for geographic queries.

## 1. Purpose and design principles

PostgreSQL stores the **authoritative structured data**: users, destinations, tourist points of interest (POIs), categories, preferences, favorites, and derived rating summaries. It does **not** store authoritative review text or activity history: those belong to MongoDB. POI embeddings belong to Qdrant.

The design follows the TABDD modeling sequence: entities → workloads → relationships → patterns. It supports W01 (listing), W02 (details), W03 (radius search), W05 (recommendations), W06 (favorites), W07 (preferences), and W10 (user profile CRUD).

## 2. Entity–relationship diagram

```mermaid
erDiagram
    USERS ||--o{ FAVORITES : saves
    POINTS_OF_INTEREST ||--o{ FAVORITES : is_saved_in
    USERS ||--o{ USER_PREFERENCES : selects
    CATEGORIES ||--o{ USER_PREFERENCES : is_selected_in
    DESTINATIONS ||--o{ POINTS_OF_INTEREST : contains
    CATEGORIES ||--o{ POINTS_OF_INTEREST : classifies

    USERS {
        uuid id PK
        varchar display_name
        varchar email UK
        timestamptz created_at
        timestamptz updated_at
    }
    DESTINATIONS {
        uuid id PK
        varchar name
        text description
        varchar region
        varchar country_code
        geography center_location
        numeric rating_average "derived NUMERIC(3,2)"
        integer rating_count "derived"
        timestamptz ratings_updated_at
        timestamptz created_at
        timestamptz updated_at
    }
    CATEGORIES {
        smallint id PK
        varchar slug UK
        varchar name
    }
    POINTS_OF_INTEREST {
        uuid id PK
        uuid destination_id FK
        smallint category_id FK
        varchar name
        text description
        geography location
        numeric rating_average "derived NUMERIC(3,2)"
        integer rating_count "derived"
        timestamptz ratings_updated_at
        varchar content_hash
        varchar synced_content_hash
        timestamptz embedding_synced_at
        timestamptz created_at
        timestamptz updated_at
    }
    USER_PREFERENCES {
        uuid user_id PK,FK
        smallint category_id PK,FK
        timestamptz created_at
    }
    FAVORITES {
        uuid user_id PK,FK
        uuid poi_id PK,FK
        timestamptz created_at
    }
```

**Important:** The diagram represents *only* the relational database. `Review` and `ActivityEvent` are MongoDB documents that hold stable IDs referencing users and POIs/destinations. Qdrant points use the POI UUID as a stable external identifier (or an equivalent deterministic ID mapping). These are **cross-database references**, not SQL foreign keys.

## 3. Tables and attributes

| Table | Primary key | Main fields | Main relationships / constraints |
|---|---|---|---|
| `users` | `id UUID` | `display_name`, `email`, timestamps | Unique `email`; parent of favorites and preferences |
| `destinations` | `id UUID` | `name`, `description`, `region`, `country_code`, `center_location`, derived ratings, timestamps | One destination has zero or more POIs |
| `categories` | `id SMALLINT` | `slug`, `name` | One category can classify many POIs and be selected by many users |
| `points_of_interest` | `id UUID` | `destination_id`, `category_id`, `name`, `description`, `location`, derived ratings, embedding sync metadata, timestamps | Each POI belongs to exactly one destination and one primary category |
| `user_preferences` | (`user_id`, `category_id`) | `created_at` | N:M users ↔ categories; no duplicate preference |
| `favorites` | (`user_id`, `poi_id`) | `created_at` | N:M users ↔ POIs; no duplicate favorite |

**Location:** Use `geography(Point, 4326)` in `points_of_interest.location`, with longitude/latitude inserted in the correct order. Destinations also have an optional `center_location geography(Point, 4326)` for a representative center; it does not describe the destination boundary. PostGIS enables meter-based distance queries such as `ST_DWithin` (W03). A POI must have a valid coordinate in the initial dataset; `NOT NULL` is proposed.

**Rating projections:** `rating_count` and `rating_average` on both `destinations` and `points_of_interest` are **derived from MongoDB reviews**, not the source of truth. Defaults: `rating_count INTEGER NOT NULL DEFAULT 0`, `rating_average NUMERIC(3,2) NULL` when no reviews exist; otherwise calculate the arithmetic mean and round to two decimal places (PostgreSQL `ROUND(..., 2)`). Changes are recomputed for the affected target and propagated asynchronously/retryably (B03). Constraints enforce count ≥ 0 and average between 1 and 5 when present, with `rating_count = 0` iff `rating_average IS NULL`. `ratings_updated_at TIMESTAMPTZ` records the most recent successful projection refresh; it is not an ordering guarantee. Concurrent refreshes must be serialized per target (or guarded by a version token), with periodic reconciliation as a safety net.

## 4. Cardinalities and reasons

1. **Destination 1:N POI:** each POI references exactly one destination with `destination_id NOT NULL`; a destination may have zero POIs. This simplifies W01/W02 and avoids ambiguous ownership. If cross-city/overlapping destinations become necessary, replace it with an association table; this is deliberately **not** in the initial scope.
2. **Category 1:N POI:** a POI has one **primary** category (museum, park, restaurant, etc.). Multi-category tagging is deferred; if needed, introduce `poi_categories` N:M.
3. **User N:M POI via favorites:** composite key (`user_id`, `poi_id`) avoids duplicates and supports W06.
4. **User N:M Category via user_preferences:** a preference is an explicitly chosen category rather than an opaque profile field. This provides referential integrity and supports category-based cold-start recommendations (W07/W05).
5. **Review → destination or POI:** review documents in MongoDB contain `target_type` (`destination` or `poi`) plus `target_id`. The application validates their targets in PostgreSQL; there is no cross-database FK. A destination review is not automatically a review of its POIs, or vice versa.
6. **User → activity event:** events in MongoDB reference `user_id`; event-specific POI references are optional and depend on event type.

## 5. Query-driven design and preliminary indexes

| Workload | Query / operation | Proposed structure or index | Rationale |
|---|---|---|---|
| W01 | List POIs by destination and/or category | B-tree `(destination_id, category_id, id)` **and candidate** `(category_id, id)` for category-only searches | Leading column of the first index does not efficiently support category-only filtering; benchmark both common access paths |
| W02 | Load POI/destination by ID | Primary-key B-tree | Fast authoritative details; MongoDB independently retrieves reviews |
| W03 | POIs within a radius | GiST index on `location` | Supports PostGIS spatial filtering; benchmark indexed and nonindexed cases |
| W05 | Recommend by user preferences | `user_preferences` composite PK; category access index only if queries require reverse lookup | Avoid indexing every column without a workload |
| W06 / POI deletion | Retrieve favorites by user / locate favorites referencing a POI | `favorites` composite PK `(user_id, poi_id)` plus candidate B-tree `(poi_id)` | PK supports user lookups; reverse index supports cleanup and FK checks when deleting a POI |
| W07 | Read/update user's category preferences | `user_preferences` composite PK `(user_id, category_id)` | Efficient per-user lookup and uniqueness |
| W10 | Login/lookup by email; update profile by ID | Unique index on `users.email`; primary-key index | Fast profile identification and updates |

Indexes are **candidates**, not measured improvements. The Part II.B relational scenario will specifically test **W03** (radius query) with and without the GiST index, using representative data, identical parameters, `EXPLAIN (ANALYZE, BUFFERS)`, repeated timings, and notes on query selectivity. Indexes on FK columns are not automatically created by PostgreSQL and must be added where justified. In particular, evaluate `points_of_interest(category_id, id)` for category-only listing, and `favorites(poi_id)` for POI deletion/cleanup; `points_of_interest(destination_id, category_id, id)` already provides destination-leading access. Neither reverse access path is covered efficiently by the respective existing index.

### Example geographic query (illustrative)

```sql
SELECT id, name,
       ST_Distance(location, q.center) AS distance_m
FROM points_of_interest
CROSS JOIN (
    SELECT ST_SetSRID(ST_MakePoint(-8.611, 41.149), 4326)::geography AS center
) q
WHERE ST_DWithin(location, q.center, 2000)
ORDER BY location <-> q.center, id
LIMIT 50;
```

This is a **proposed query**, not a benchmark result. The `<->` operator supports index-assisted KNN ordering with an appropriate GiST index; for `geography`, its sphere-distance ranking can differ slightly from the spheroidal `ST_Distance` value displayed. Compare radius-filtered and KNN-based strategies during W03 experiments.

## 6. Data ownership and consistency

- **PostgreSQL owns** user, destination, POI, category, preference and favorite records.
- **MongoDB owns** reviews and activity events; it uses stable external references (`user_id`, `target_type`, `target_id`).
- **Qdrant owns no canonical POI data**: embeddings and filter payloads are derived projections of PostgreSQL content.
- **Qdrant payload candidates:** `category_id`, `destination_id` and POI coordinates (plus stable `poi_id`). The vector model must define their exact representation, geo-filter strategy and payload indexes; these values are derived from PostgreSQL rather than independently owned.
- **Embedding input:** a deterministic, versioned, normalized combination of POI `name`, primary category label and `description` (e.g. `v1\nname: ...\ncategory: ...\ndescription: ...`). `content_hash VARCHAR(64)` is the SHA-256 hex digest of this exact input. `synced_content_hash VARCHAR(64)` records the content version successfully indexed in Qdrant, and `embedding_synced_at TIMESTAMPTZ` records the last successful sync. Rows where the hashes differ (including NULL) require synchronization; retries upsert by stable POI ID and mark success only after Qdrant acknowledges. Updating textual content triggers re-embedding; changing location/category also requires Qdrant payload synchronization, tracked by a separate payload reconciliation step (or by a combined projection hash in the implementation). A category-label change may also affect the embedding input, even without a direct POI edit.
- **User deletion policy:** physically delete the relational profile after a resumable workflow anonymizes MongoDB public reviews (`user_id = null`, generic display label), removes identifiable activity history and handles favorites/preferences. This releases the unique email value. The initial PoC uses explicit demo-user selection, **not real authentication**; no password credential is stored and the interface must not claim secure login.
- Changes to reviews trigger a retryable *full aggregation for the affected target* in MongoDB and a rating-summary update in PostgreSQL. Choose **per-target serialized refreshes** in the initial implementation to prevent stale concurrent writes; maintain `ratings_updated_at` for monitoring and run periodic reconciliation after failures. The timestamp by itself does not enforce write ordering.
- Deleting a user follows the physical deletion/anonymization policy above: remove favorites and preferences, remove identifiable activity events, anonymize existing public reviews, then delete the account. The application coordinates this resumable process across databases.
- Deleting a POI/destination requires an explicit policy for dependent favorites, review targets, and Qdrant vectors. Do not rely on SQL cascades to solve cross-database references.

## 7. Trade-offs and alternatives

| Design choice | Benefit | Trade-off / alternative |
|---|---|---|
| One destination per POI | Simple ownership and FK enforcement | Overlapping/multiple destination membership requires association table |
| One primary category per POI | Simple filtering and consistent preferences | Multi-category POIs require N:M `poi_categories` |
| Separate `user_preferences` table | Referential integrity, extensibility, efficient filtering | More joins than a single serialized profile field |
| Rating summaries in PostgreSQL | Fast W02 detail screens and popularity fallback | Eventually consistent derived data; updates require reconciliation |
| Geographic coordinates in PostGIS | Mature radius operators and spatial indexes | Another extension/configuration step; coordinate metadata duplicated to Qdrant for hybrid search |

## 8. Decisions to validate in Week 9

1. Should a POI always belong to exactly one destination, or do we need N:M?
2. Is a single primary category sufficient, or should POIs support multiple categories?
3. Is an optional destination `center_location` sufficient, or should destination regions/boundaries also be represented? (W03 remains POI-focused.)
4. Do we need destination favorites as well as POI favorites? (Current baseline supports POI favorites.)
5. Is retaining anonymized public reviews after account deletion acceptable for the proof of concept?
6. Confirm per-target serialized rating refreshes and the projection reconciliation schedule; define payload synchronization tracking separately from text-embedding hash tracking.

## 9. Next deliverables

- `docs/modeling/mongodb-model.md`: review/activity document examples, access patterns, indexing, referencing vs embedding, design patterns and deletion policies.
- `docs/modeling/vector-model.md`: embedding pipeline, Qdrant collection schema and payload, hybrid filtering, similarity strategy.
- `docs/architecture/system-architecture.md`: end-to-end architecture and three cross-database integration flows.
- `database/relational/schema.sql`: executable DDL after reviewing the ERD and constraints.
- `docs/ai-usage.md`: declaration of AI assistance, as required by the project specification.

## 10. Course references

- TABDD T06 — *Data Modeling and Schema Design Patterns*: modeling should be based on entities, workloads, relationships and appropriate patterns.
- TABDD T07 — *Polyglot Persistence and Modelation*: application-coordinated persistence, data ownership, redundancy and cross-database consistency.
- TABDD Project — *Smart Tourism Platform*: Part I schemas and architecture; Part II application integration and indexing experiments.
