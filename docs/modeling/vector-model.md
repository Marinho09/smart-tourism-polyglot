# Smart Tourism Platform — Vector Data Model (Qdrant)

**Status:** proposed design for the Week 9 discussion; not yet implemented or benchmarked.  
**Related documents:** `docs/modeling/workloads.md`, `docs/modeling/relational-model.md`, `docs/modeling/mongodb-model.md`.  
**Persistence:** Qdrant for **derived** POI embeddings and filter metadata; PostgreSQL remains the source of truth for POIs, destinations, categories, and coordinates.

## 1. Requirements and scope

The design follows TABDD T06's **Entities → Workloads → Relationships → Patterns** methodology and T07's **Application-Coordinated Polyglot Persistence** approach. The Python backend orchestrates retrieval and handles cross-database synchronization.

| ID | Operation | Databases | Design assumption | Target p95 (end-to-end) |
|---|---|---|---:|---:|
| W04 | Natural-language semantic search with category/geographic filtering | Qdrant + PostgreSQL | 10,000/day | 500 ms |
| W05 | Personalized recommendations | PostgreSQL + MongoDB + Qdrant | 5,000/day | 700 ms |
| B02 | Initial vector generation and bulk indexing | PostgreSQL → Qdrant | ~20,000 POIs | Batch job |
| B04 | Re-index changed POI text or metadata | PostgreSQL → Qdrant | Incremental, retryable | Background job |

**Scale assumption:** 20,000 POIs produce approximately 20,000 vectors. These are design/benchmark hypotheses rather than observed production data. The platform supports Portuguese and English tourist text/queries. Reviews and activity events **are not separately embedded** in the initial implementation; MongoDB remains authoritative for them.

## 2. Embedding model and text preparation

**Initial model:** `intfloat/multilingual-e5-small`, a pretrained multilingual text embedding model with **384 dimensions**. Choose it for multilingual retrieval and manageable inference/storage cost in a student PoC. No model training is required. Model effectiveness on the actual tourism dataset must be checked; this is a baseline, not a claim of optimal accuracy.

- **Indexing:** use the model's required `passage: ` prefix for POI text.
- **Searching:** use the `query: ` prefix for user natural-language searches.
- **Similarity:** `Cosine` in Qdrant; normalize vectors consistently at embedding time if the model wrapper supports it.
- **Language:** preserve accents and meaningful text; normalize whitespace and nulls; use UTF-8; do not translate all content by default.
- **Versioning:** pin the embedding model version/revision and text-template version in project configuration. A model or template change requires rebuilding vectors (a new collection is safer than mixing dimensions or incompatible embedding spaces).

A deterministic input string, aligned with the relational model, is:

```text
v1
name: Jardim Botânico do Porto
category: park
description: Jardim histórico com áreas verdes e percursos tranquilos.
```

The actual encoder input is `passage: ` followed by the string above. **`content_hash` is SHA-256 of the canonical unprefixed string**, encoded as UTF-8; keep this definition consistent with `relational-model.md`. Include the category **label**, not just its ID, so that it informs semantics. If a category label changes, dependent POIs require re-embedding. Do not include coordinates in the text input: coordinates belong in the geographic payload and can change without altering semantic text.

## 3. Qdrant collection and point schema

**Collection name:** `poi_embeddings_v1`  
**Vector configuration:** one dense vector per POI, `size=384`, `distance=Cosine`.  
**Identity:** point ID equals the corresponding PostgreSQL POI UUID (or a deterministic reversible UUID mapping; UUID-format IDs supported by the chosen client/API). Never create a random fresh vector ID on each upsert.

Example payload (illustrative; numeric coordinates are not real data for the named place):

```json
{
  "id": "25c9471e-5a3f-46c4-9ee8-b560cb90c786",
  "vector": "<384 float values>",
  "payload": {
    "poi_id": "25c9471e-5a3f-46c4-9ee8-b560cb90c786",
    "destination_id": "c9f21069-5a3d-45b8-8d46-8353a47c63a7",
    "category_id": 4,
    "location": { "lat": 41.15, "lon": -8.63 },
    "content_hash": "<64-character SHA-256 hex digest>",
    "model_version": "multilingual-e5-small@pinned-revision",
    "text_template_version": "v1"
  }
}
```

**Important:** the actual `vector` value is a numeric array, not the placeholder string above. The illustrative payload is JSON-shaped documentation, not a valid record to insert unchanged. Exact property types in Qdrant: `category_id` integer; `destination_id`, `poi_id`, hash and versions as strings; `location` a geo point with `lon` and `lat` as decimal-degree numbers. Longitude is **not** latitude; use explicit names when converting PostGIS coordinates to the Qdrant payload.

**Payload indexes (initial candidates):** `category_id` as `integer`, `destination_id` as `keyword`, `location` as `geo`. Evaluate these indexes against W04 selectivity and insertion overhead. Qdrant vectors are derived data; the backend reads canonical descriptions, ratings, status and display details from PostgreSQL after obtaining candidate IDs.

A deleted/inactive POI must be removed from Qdrant (eventual cleanup) and **also checked against PostgreSQL on every result hydration**, so stale points are not displayed while cleanup is pending. Do not rely on the Qdrant payload as an authorization or source-of-truth mechanism.

## 4. Hybrid natural-language + geographic search (W04)

Example: **“Restaurantes tradicionais perto do centro histórico do Porto.”**

**Chosen baseline: Qdrant-first geo-filtered semantic search.**

1. Parse the query into (a) semantic intent, (b) explicit category, and (c) a geographic center and radius. For the PoC, extract category/center via controlled UI inputs or a deterministic parser; **do not claim a free-text query parser understands every geographic expression**.
2. Resolve the geographic center to verified coordinates: e.g., user-supplied map location or a selected destination center from PostgreSQL (`destinations.center_location`). A destination center is a point, **not** a boundary.
3. Encode the semantic text with the E5 `query: ` prefix.
4. Query Qdrant with vector similarity **and** payload filters: category, destination (if supplied), and `geo_radius` around the selected center. Qdrant returns top-k POI IDs and scores.
5. Retrieve those IDs in a **single batched PostgreSQL query**; discard logically deleted/invalid POIs, verify current category/location if strict correctness is needed, preserve vector ranking, and return authoritative POI attributes.
6. If the payload is stale, filter invalid results and optionally retrieve a larger candidate set; schedule reconciliation. No assumption of atomic cross-database writes.

**Alternative for experiments:** PostgreSQL/PostGIS-first candidate filtering followed by semantic ranking, but this requires passing/using candidate IDs and risks large ID filters. Compare latency, recall and complexity for small versus large radii before switching. `ST_DWithin` remains the authoritative geographic operation for W03, separate from W04's Qdrant geofilter.

**Geo note:** Qdrant `location` should use `{ "lon": ..., "lat": ... }` and the radius condition should be specified in meters. Choose explicit, testable radii (e.g., 1 km, 5 km, 20 km). The initial top-k may be 20, with the UI displaying 10; both are tuning assumptions.

## 5. Content-based personalized recommendations (W05)

No collaborative filtering or separately trained recommendation model is required for the initial PoC.

1. **PostgreSQL:** retrieve active user's favorites and category preferences.
2. **MongoDB:** retrieve most recent `poi_view` activity events via the documented compound index `{user_id, event_type, created_at}`; `semantic_search` events are retained for history, but their raw text is **not** used in the baseline recommendation vector.
3. **Qdrant:** retrieve vectors for the POIs favorited or recently viewed (skip absent/deleted IDs).
4. Construct a **weighted normalized mean** of available POI vectors: a simple starting rule is favorite weight 3 and recent view weight 1, deduplicating repeated views or capping per-POI contributions. Re-normalize the resulting mean before similarity search. These weights are **design assumptions**, to be tested.
5. Search Qdrant for nearby POIs, optionally filtering/preferentially selecting the user's preferred categories. Exclude already-favorited POIs; batch-hydrate active results from PostgreSQL.
6. **Cold start:** if no favorite/view vector exists, use preferred categories and highly rated/popular POIs from PostgreSQL (rating count and rating average, with minimum evidence threshold). If preferences are also absent, show a non-personalized popular/diverse list. Avoid labeling this fallback as personalized vector search.

**Trade-off:** a centroid is interpretable and cheap, but may blur distinct interests (e.g., museums and beaches). A future improvement is to search separately per interest group and blend results. Do not assume popularity alone proves quality: filter on minimum rating count where relevant.

## 6. Synchronization, consistency and failure recovery (B02/B04)

The app follows **Application-Coordinated Polyglot Persistence**. Qdrant is not a second source of truth.

### 6.1 Initial bulk load (B02)

- Load active POIs and their category labels from PostgreSQL in deterministic batches.
- Build the canonical text template and compute `content_hash`.
- Encode text in batches using the pinned multilingual embedding model.
- Upsert points into `poi_embeddings_v1` with stable IDs and payloads.
- Confirm completion/acknowledgement and record successful sync metadata in PostgreSQL.
- Maintain progress/checkpoint logging to rerun failed batches; never mark a row synchronized before a successful upsert.

### 6.2 Incremental updates (B04)

Relational fields proposed previously: `content_hash`, `synced_content_hash`, `embedding_synced_at` on `points_of_interest`.

- **Text/name/category-label change:** recompute canonical text/hash; re-embed if the new `content_hash` differs from `synced_content_hash`.
- **Coordinates/destination/category ID changed, but text unchanged:** update Qdrant payload without unnecessarily regenerating the vector.
- **Tracking caveat:** these three relational fields **do not detect payload-only drift**. Add a canonical `payload_hash` and `synced_payload_hash` (or a dedicated durable synchronization/outbox table); keep the relational and vector documents aligned once this is implemented. This is an explicit required follow-up to the relational ERD, not a claim that existing fields are enough.
- **Concurrency:** a queued old version must not overwrite a newer vector. Process updates serially per POI, or guard completed sync metadata by the expected version/hash and retry from the current PostgreSQL snapshot. Reconcile Qdrant payload hash against PostgreSQL periodically. Simple stable-ID upsert is **idempotent for repeated same-version updates**, but is not by itself sufficient to prevent out-of-order writes.
- **Deletes:** use logical deletion in PostgreSQL, exclude deleted POIs from application results immediately, enqueue vector deletion and retry until successful. MongoDB review documents can remain stored but hidden according to the existing deletion policy.
- **Failures:** log and retry with backoff; run reconciliation for missing, stale, orphaned or duplicate vectors. Background eventual consistency is acceptable if clearly disclosed and guarded during result hydration.

**Outbox option:** an `embedding_sync_jobs` relational table can record POI ID, version, operation, status, attempts and last error; prefer this if the implementation needs reliable recovery across process crashes. A periodic full scan is simpler but less efficient. Pick the final mechanism during implementation and document the trade-off.

## 7. Query and indexing experiments (Part II.B)

The Qdrant experiment must represent **W04**, not an unrelated artificial similarity query.

**Primary comparison:** for the same collection, dataset and query set:

- **Exact search** (`SearchParams(exact=True)`): exhaustive/brute-force vector comparison, serving as the baseline for top-k quality.
- **Approximate indexed search** (`exact=False`, HNSW enabled): measure the speed/quality trade-off. Tune `hnsw_ef` where useful.

Qdrant's `exact=True` *bypasses* the HNSW search path; it is **not literally deleting the index**. State this distinction clearly in the report. If a strict physical no-index experiment is required by the professor, benchmark a separately configured collection with vector indexing disabled (supported by the installed Qdrant version) against an indexed collection, and verify configurations. Do not claim these are equivalent without checking.

**Secondary analysis:** compare category/location payload-filtered searches with and without relevant payload indexes in two controlled collections if possible. Measure filter selectivity and payload-index overhead separately from the HNSW comparison.

**Report:** number of vectors; dimension (384); model revision; query texts and language; top-k; filter/radius; exact/ANN configuration; warm-up and repeated-query procedure; median and p95 latency; indexing/storage cost; Recall@10 of ANN against exact top-10 results (and, where possible, semantic relevance judgments). Repeat with several geographic radii and category selectivities. Query execution time alone does not prove vector relevance; search latency and Recall@10 are complementary.

The three required Part II.B scenarios across the overall project remain:

| Database | Workload | Comparison |
|---|---|---|
| PostgreSQL/PostGIS | W03 | Spatial query with/without GiST index |
| MongoDB | W02 | Recent target reviews with/without compound index |
| Qdrant | W04 | Exact vector scan vs indexed approximate HNSW (plus optional payload-index study) |

**No measurements have been performed yet**; target p95 values are goals for later validation.

## 8. Relationships and architectural trade-offs

| Topic | Decision | Cost / mitigation |
|---|---|---|
| POI → vector | One active POI → one point with stable POI UUID | Cross-DB reconciliation required |
| Canonical POI attributes | PostgreSQL owns | Extra batched hydration after Qdrant search |
| Filter payload | Duplicate category, destination and coordinates | Eventual consistency; drift detection and verification |
| Embedding model | Multilingual E5 small, 384-dim baseline | Verify Portuguese/English relevance and rebuild when changing model |
| W05 profile | Weighted mean of favorite/view vectors | Cold-start fallback; weak multi-interest representation |
| Geographic search | Qdrant payload geo filter for W04, PostGIS for W03 | Two geographic implementations and sync overhead |
| Cross-DB transactions | Not assumed | Retry, versioning, reconciliation, defensive hydration |

## 9. Open decisions for Week 9 discussion

1. Is Qdrant-first geographic filtering preferable to PostGIS-first filtering for the expected search radii and category selectivity?
2. Should the system add `payload_hash`/`synced_payload_hash` directly to `points_of_interest`, or create a dedicated outbox/sync table?
3. What should be the exact model revision, text truncation policy, batch size and embedding quality evaluation examples?
4. What are acceptable ranking and latency trade-offs for W04 exact versus ANN searches on a 20,000-vector corpus?
5. Should preferred categories be hard filters or ranking boosts in W05? The baseline uses categories as optional filters, with a fallback to avoid empty results.
6. Can a POI have multiple language-specific descriptions? Baseline: one multilingual textual representation/vector per POI; revisit if bilingual content quality requires it.

## 10. References

**Course documents:** TABDD Project (Part I design, Part II cross-database functionality and three indexing scenarios); T06 *Data Modeling and Schema Design Patterns*; T07 *Polyglot Persistence and Modelation*.

**Technical specifications to verify during implementation:**

- E5 model card: https://huggingface.co/intfloat/multilingual-e5-small
- Qdrant search: https://qdrant.tech/documentation/search/
- Qdrant payload data types: https://qdrant.tech/documentation/concepts/payload/
- Qdrant filtering: https://qdrant.tech/documentation/search/filtering/

**AI-use declaration:** record assistance and verification in `docs/ai-usage.md`, as required by the project statement.
