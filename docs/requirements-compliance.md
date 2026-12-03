# TABDD requirements compliance audit

**Audit date** Â· 3 December 2026
**Scope** Â· Local Smart Tourism Platform working tree, including the FastAPI
and Streamlit files that are absent from the published baseline `3bed52f`.

The official source is the attached seven-page **Project_TABDD (1).pdf**,
*Polyglot Persistence Project â€” Smart Tourism Platform*. The original PDF was
inspected directly. Page references below follow its printed numbers. The
PDF defines the assessment criteria and submission rules. This audit applies
them to the current project. Its implementation and packaging steps remain
proposed work for a later milestone.

**Verdict:** The three persistence systems, persisted vector search, W02/W04/W05
integration, and measured indexing work are demonstrable. The application is
still a read-only demo. Destination favourites, profile management, preference
editing, activity history, and review writes are mandatory gaps. A standalone
final report and submission ZIP are also missing from the inspected repository.

## Evidence and status convention

**Complete** means the requirement is supported by implementation or a finalized
artifact with sufficient evidence. **Partial** means a usable subset, evidence
gap, or submission caveat remains. **Missing** means the required user operation
or deliverable could not be found. **Critical** marks a mandatory submission gap
or a mandatory component to preserve. **Important** marks work needed to make
the evidence defensible or the submission reproducible. **Optional** marks
enhancements beyond the minimum.

- **API-U / API-I:** [API unit tests](../backend/tests/test_api.py) and
  [three-store API integration tests](../backend/tests/test_api_integration.py).
  API-I covers W01â€“W05 against real services and E5 vectors. Unit tests cover
  validation, paging, hidden-target behavior at the route boundary, ordered
  hydration, weighted recommendations, and degraded responses.
- **UI-U / UI-I:** [HTTP and helper tests](../frontend/tests/test_frontend.py)
  and [Streamlit interaction test](../frontend/tests/test_frontend_live.py).
  UI-I uses Streamlit AppTest and real FastAPI over HTTP on the seeded small
  stack. It exercises all five views and checks that profile changes clear
  recommendations. It does not measure browser layout or component latency.
- **DATA / JOBS:** [generator tests](../backend/tests/test_tourism_data.py),
  [ingestion replay](../backend/tests/test_ingest_integration.py),
  [queue and migration tests](../backend/tests/test_background_jobs.py), and
  [Qdrant and MongoDB smoke scripts](../scripts/storage.ps1). The benchmark
  milestone archived its [10-test transcript](benchmarks/tests.txt).
- **BENCH:** [benchmark methodology and results](benchmarks/README.md),
  [full dataset verification](benchmarks/full-dataset-verification.txt),
  and [artifact verification](benchmarks/verification.json). During this audit,
  p50 and p95 were recomputed from all 2,040 CSV samples and Qdrant Recall@10
  was recomputed from archived reference IDs. The timings are prior observed
  benchmark results. This audit did not retime them.
- **OpenAPI:** Generated from [FastAPI](../backend/app/main.py) during the
  audit. All eight public application routes are GET. [The PostgreSQL
  adapter](../backend/app/stores.py#L59) sets
  `default_transaction_read_only=on`, the MongoDB adapter only reads, and
  Qdrant POST requests are search and fetch operations. Administrative writes
  during initialization, ingestion and reconciliation are separate from API
  feature writes.

### Checks repeated during this audit

| Command | Observed result |
|---|---|
| `python -m unittest discover -s frontend/tests -v` | 8 passed, including live Streamlit interactions with the FastAPI server. |
| `python -m unittest discover -s backend/tests -p "test_api*.py" -v` | 9 passed, including live PostgreSQL, MongoDB and Qdrant/E5 integration. |
| `python -m unittest discover -s backend/tests -p test_tourism_data.py -v` | 6 passed. |

These 23 checks ran against the existing isolated small dataset where
applicable, with the live-test flags enabled. Database-writing migration and
ingestion suites were not rerun in this audit. Their historical results are
identified above as archived evidence.

## Requirements traceability matrix

| Official requirement | Workloads | Implementation files and functions | Existing tests | Execution or artifact evidence | Status | Priority | Minimum work to comply |
|---|---|---|---|---|---|---|---|
| At least three database paradigms (Â§1, pp. 1â€“2) | W01â€“W05, B01â€“B03 | [Compose](../docker-compose.yml), [PostGIS schema](../database/relational/schema.sql), [MongoDB validators/indexes](../database/nosql/init.js), [Qdrant initialization](../database/vector/init.py) | API-I, DATA, storage smoke checks | All three Docker services participated in API and data verification. | Complete | Critical | Preserve the three-service setup and show it in the demo. |
| Define schemas and justify paradigm choices, organization, relationships, operations and architecture (Part I, pp. 4â€“5) | W01â€“W10, B01â€“B06 | [Architecture overview](architecture/overview.md), [system architecture](architecture/system-architecture.md), [relational](modeling/relational-model.md), [MongoDB](modeling/mongodb-model.md), [vector](modeling/vector-model.md) models and [workloads](modeling/workloads.md) | DATA, JOBS and API-I validate implemented components | The models justify authoritative PostgreSQL catalog, MongoDB documents and derived Qdrant projections. Current deliverable status and destination favourites need alignment. | Partial | Important | Retain the rationale, label implemented and planned pieces accurately, and document the new favourites model once built. |
| Generate, persist, index and use embeddings for similarity, with model rationale (Â§4, p. 2) | B02, B04, W04, W05 | [Pinned E5](../backend/app/embeddings.py), [vector projection](../scripts/ingest.py#L203), [Qdrant initialization](../database/vector/init.py), [Qdrant adapter](../backend/app/stores.py#L188), [model rationale](modeling/vector-model.md#2-embedding-model-and-text-preparation) | API-I W04/W05, DATA | BENCH verified 20,000 real indexed 384-dimensional E5 vectors. API-I and UI-I exercised live semantic search. | Complete | Critical | Keep revision, query/passage prefixes and index configuration in the final report. |
| Use a sufficiently large, suitable dataset with varied information (Â§5, pp. 2â€“3) | B01â€“B03, W01â€“W05 | [Generator](../scripts/tourism_data.py), [description generator](../scripts/tourism_descriptions.py), [ingestion](../scripts/ingest.py) | DATA | BENCH verified 300 destinations, 20,000 POIs and vectors, 50,000 users and 500,000 reviews. The small dataset includes 1,000 activity events. Benchmark activity count is zero by experiment scope. | Complete | Important | Report each dataset's actual counts. Use the small seeded activity dataset for the history demo. |
| Python backend performs application reads and writes across stores as needed (Part II.A, p. 5) | W01â€“W10, B03 | [FastAPI routes](../backend/app/main.py#L131), [read adapters](../backend/app/stores.py), [offline ingestion](../scripts/ingest.py) | API-U, API-I and DATA cover reads and loader writes | OpenAPI exposes eight GET routes. No application write route exists. | Partial | Critical | Add feature writes in PostgreSQL for profiles, preferences and destination favourites, and in MongoDB for reviews and activity. Demonstrate persistence and cross-store rating updates. |
| Functional frontend for the main features (Â§3, p. 2 and Part II.A, p. 5) | W01â€“W10 | [Streamlit views](../frontend/app.py#L244), [HTTP client](../frontend/api.py#L41), [launch guide](../README.md#streamlit-frontend--milestone-5) | UI-U, UI-I | All five read views exercised live. There are no forms or views for the required profile writes, favourites, history, or review management. | Partial | Critical | Add simple Streamlit controls for these workflows through FastAPI and test the complete demo path. |
| Consult destination and POI tourist information (Â§6, p. 3) | W01, W02 | [Catalog and detail routes](../backend/app/main.py#L131), [Explore and POI Details](../frontend/app.py#L114) | API-I destination and POI assertions, UI-I Explore and POI Details | Destinations can be listed and opened through the API. Streamlit displays names in filters and cards, but has no destination-detail view. | Partial | Important | Open a destination and its description, rating, and reviews from the frontend. Reuse the existing destination detail endpoint. |
| Explore by location and geographic criteria (Â§6, p. 3) | W03 | [Catalog.list_pois](../backend/app/stores.py#L86), [Nearby Places](../frontend/app.py#L159) | API-U radius validation, API-I and UI-I | Live radius results include distances, and W03 compared five radii over 20,000 active POIs. | Complete | Important | Keep one demonstrable radius/filter example. |
| Create and manage a user profile (Â§6, p. 3) | W10, B05 | [Users schema](../database/relational/schema.sql#L3), [Catalog.user_context](../backend/app/stores.py#L132), [For You selector](../frontend/app.py#L205) | API-U covers missing/inactive recommendation user; JOBS tests deletion retry only | Seeded profiles can be selected. No profile creation, public profile read, or profile update is exposed. | Missing | Critical | Add create/read/update for the demo profile and a minimal UI. Account deletion is a repository design decision and should remain explicitly scoped until its lifecycle is implemented. |
| Users can define preferences (Â§6, p. 3) | W07, W05 | [user_preferences](../database/relational/schema.sql#L52), [Catalog.user_context](../backend/app/stores.py#L132), [generator](../scripts/tourism_data.py) | DATA covers generated preferences, API-U covers their use in fallback | Stored preferences influence recommendations, but users cannot set or edit them. | Missing | Critical | Add read and replace-category-preferences operations with validation, a Streamlit selector, and an update/reload test. |
| Save favourite **destinations** (Â§6, p. 3) | W06, W05 | [favorites](../database/relational/schema.sql#L59) stores `(user_id, poi_id)`; [Catalog.user_context](../backend/app/stores.py#L132) reads POI IDs | DATA checks seeded POI favourites; API-U/API-I cover POI exclusions in W05 | No destination FK in favourites and no save/list/remove API or UI for either target type. | Missing | Critical | Add a destination-favourite relationship via a safe migration, with save/list/remove and a demo UI. Preserve existing POI favourites and W05 behavior. |
| Users can view their activity history (Â§6, p. 3) | W09, W05 | [activity_events validator and indexes](../database/nosql/init.js), [Documents.recent_views](../backend/app/stores.py#L177), [event generator](../scripts/tourism_data.py) | DATA verifies event references; API-U/API-I exercise internal use | The API internally reads recent `poi_view` events. It exposes no history or activity-recording route. The repository's W09 is a write workload, so history needs an explicit read path. | Missing | Critical | Expose bounded per-user history with time ordering. Show it in Streamlit and record at least one supported real interaction so the demo shows fresh data alongside fixtures. |
| Rate destinations and POIs, and create, view and manage comments and reviews (Â§6, p. 3) | W02, W08, B03 | [W02 details](../backend/app/main.py#L88), [Documents.reviews](../backend/app/stores.py#L167), [review validation](../database/nosql/init.js), [rating projection](../scripts/ingest.py#L136), [B06](../scripts/reconcile.py#L92) | API-I checks ordered reads for both targets; API-U covers unavailable reviews; DATA verifies rating projection | Both targets return persisted reviews and derived ratings. Streamlit displays POI reviews. API and UI lack review create/edit/delete and author write checks. | Partial | Critical | Add review CRUD for both target types with active-user/target and author checks. Update ratings through the durable refresh path and test write, reread, edit and delete. |
| Natural-language semantic search via the vector database (Â§6, p. 3) | W04, B02 | [semantic route](../backend/app/main.py#L158), [QueryEncoder](../backend/app/embeddings.py#L19), [Vectors.search](../backend/app/stores.py#L205), [Semantic Search](../frontend/app.py#L174) | API-U checks validation and batch/rank handling; API-I and UI-I use real E5 search | Live Portuguese query and filtered Qdrant results. BENCH used Portuguese and English queries. | Complete | Critical | Preserve the demo and explain controlled filters, rank, and stale-result revalidation. |
| Personalized recommendations with a defined and justified strategy (Â§6, p. 3) | W05 | [recommendations](../backend/app/main.py#L170), [interest_vector](../backend/app/main.py#L60), [For You](../frontend/app.py#L205), [architecture rationale](architecture/system-architecture.md#53-w05--personalized-recommendations-postgresql--mongodb--qdrant) | API-U tests 3:1 weights, duplicate views, exclusions and fallback; API-I and UI-I exercise personalized path | Live personalized strategy returned results and excluded existing POI favourites. Fallbacks have unit coverage. | Complete | Critical | Explain the vector, preference, and popularity paths in the demo and final report. |
| At least three distinct optimized cross-database features, including a vector feature (Â§6, p. 3 and Part II.A, p. 5) | W02, W04, W05 | [routes](../backend/app/main.py#L144), [adapters](../backend/app/stores.py), [indexes](../database/relational/schema.sql#L87) | API-U, API-I, UI-I | W02 uses two stores, W04 uses two, and W05 can use all three on the personalized path. Indexes and batched reads are implemented. | Complete | Critical | Keep all three seeded demo paths, including a user with real views and vectors. |
| Relational indexing experiment (Part II.B, pp. 5â€“6) | W03 | [postgis runner](../scripts/benchmarks.py#L48), [plans](benchmarks/postgis.json), [CSV](benchmarks/postgis-raw.csv) | API-U/API-I radius correctness and runner result equality | 600 measured requests, five radii, no-GiST and GiST plans and identical rows. | Complete | Critical | Include the method, selectivity and results in the final report. |
| NoSQL indexing experiment (Part II.B, pp. 5â€“6) | W02 | [mongo_reviews](../scripts/benchmarks.py#L88), [plans and counters](benchmarks/mongodb.json), [CSV](benchmarks/mongodb-raw.csv) | API-I verifies the read order; runner asserts matching IDs | 480 measurements on 500,000 reviews, verified `COLLSCAN` versus `IXSCAN`. Index remained in place, and the baseline query bypassed it. | Complete | Critical | Disclose the forced scan. Confirm with the instructor if a physically absent index or a separate unindexed copy is expected. |
| Vector indexing experiment with an original query without the index (Part II.B, pp. 5â€“6) | W04 | [prepare_hnsw and vector_search](../scripts/benchmarks.py#L153), [readiness](benchmarks/prepare-hnsw.json), [reference hits and timings](benchmarks/qdrant.json) | Runner captures exact and approximate hits; API-I exercises actual similarity search | 960 measurements with the same 20,000 indexed vectors, queries and filters. Exact bypasses graph traversal. Individual approximate query paths were not verified. | Partial | Critical | Keep the current recall study. Add a matched physically unindexed collection comparison with observed index state, or obtain explicit instructor acceptance of the present baseline. |
| Comparative methodology, real measurements and interpretation (Part II.B, pp. 5â€“6) | W02â€“W04 | [benchmark report](benchmarks/README.md), [artifact exporter](../scripts/benchmarks.py#L216) | Archived result equality checks and audit recomputation | 2,040 recorded samples, warm-ups, hardware and versions, p50/p95, selectivity, plans and recall. | Complete | Important | Integrate the figures and caveats into the final report, including any added control experiment. |
| Detailed final report covering Part I revisions after feedback and all Part II work (p. 6) | All | [architecture](architecture/system-architecture.md), [models](modeling), [README](../README.md), [benchmark report](benchmarks/README.md) | Supporting evidence is available in DATA, API-I, UI-I and BENCH | Existing documents cover portions of the report. No integrated final report or record of actual Week 9 feedback was found. | Partial | Critical | Assemble a single report covering design, actual feedback/revisions, implemented workflows, tests, and all experiments. Obtain feedback notes from the group. |
| Transparent declaration of AI tool usage (p. 7) | All | [AI declaration](ai-usage.md) | Documentary check | It names ChatGPT and Codex and records work through Milestone 3. It omits subsequent work recorded in this project session. | Partial | Critical | Update it with actual assistance on queue/data fixes, reconciliation, benchmarks, API, frontend, and this audit. Have the group verify contributions. |
| Deliver the report in the required ZIP by the deadline (pp. 6â€“7) | All | No final ZIP found in the repository | No packaging rehearsal found | The specification provides the deadline and format. No final submission artifact was available to verify. | Missing | Critical | Obtain class, track and student numbers. Assemble and inspect the ZIP, then submit it before the deadline. |
| Week 9 feedback session and oral presentation in weeks 13â€“14 (pp. 6â€“7) | Part I and Part II | [Week 9 prompts](architecture/system-architecture.md#9-week-9-discussion-prompts), BENCH evidence | No attendance or presentation evidence in the repository | The architecture contains preparation prompts. Attendance, feedback and presentation arrangements are external to this audit. | Partial | Important | Confirm the actual feedback and presentation slot with the group and rehearse the demo and indexing interpretation. |

## Runtime integration verified

| Feature | Database operations on its successful path | Behavior to show in the demo |
|---|---|---|
| **W02** | PostgreSQL `Catalog.detail` reads an active destination or a POI with an active parent and returns PostgreSQL rating projections. MongoDB `Documents.reviews` queries that exact type and UUID, sorts by `created_at DESC, _id DESC`, and returns up to five. | Show a destination and a POI with stored reviews. A missing target causes 404 before the MongoDB read. An unavailable MongoDB produces a catalog result with an explicit reviews status. |
| **W04** | E5 encodes the phrase. Qdrant searches the persisted `poi_embeddings_v1` vectors and applies model-version and optional destination/category/geo filters. PostgreSQL `hydrate` fetches all candidate UUIDs in one batch and rechecks activity, parent, and supplied filters. | Show semantic rank with canonical PostgreSQL names and a geographic/category restriction. The vector candidate list is bounded, so stale hits can make the final list shorter. |
| **W05** | PostgreSQL reads an active user's category preferences and POI favourites, in parallel with a MongoDB read of up to 30 `poi_view` events in the last 60 days. PostgreSQL validates active interaction POIs. Qdrant fetches matching E5 vectors and searches using a normalized weighted interest vector, excluding favourites. PostgreSQL hydrates active result POIs in rank order. | Use a known seeded user with usable vectors and demonstrate the `personalized` strategy. Preference/popularity cold start uses PostgreSQL results and is not the three-store proof. |

The exact paths are in the [FastAPI module](../backend/app/main.py), with
storage operations in the [adapters](../backend/app/stores.py). PostgreSQL is
offloaded to the thread pool and MongoDB uses its asynchronous client. The
project uses application-level orchestration and eventual consistency.

## Indexing compliance and evidence quality

| Scenario | Baseline and indexed configuration | Correctness and interpretation | Reproduction / caveat |
|---|---|---|---|
| **W03 Â· PostGIS** | Same 20,000 active POIs in a temporary relation, with no spatial index and then with a GiST on geography `location`. Exact radius filter, proximity order and 50-row page. | Same ordered results at five radii. Sequential versus bitmap/index scans in JSON plans. Indexed median fell from 63.57â€“71.70 ms to 7.89â€“18.38 ms. Wider radii showed smaller gains. | [Commands, warm-ups, raw CSV and plans](benchmarks/README.md#w03--postgresqlpostgis-radius-search). The temporary copy isolates the spatial operator. Join costs in the full API are outside timing. |
| **W02 Â· MongoDB** | Force `$natural` then explicitly hint `reviews_by_target_recent` on the same 500,000 documents. Both queries sort and limit identically. | Same review IDs for six targets. Explain shows `COLLSCAN` plus sort versus `IXSCAN`-backed retrieval. Documents examined fell from 500,000 to oneâ€“five. | [Commands, raw CSV and execution stats](benchmarks/README.md#w02--mongodb-latest-reviews). This is a genuine scan without index use, with the physical compound index retained. |
| **W04 Â· Qdrant** | Exact search and ANN-permitted mode on a single collection. Qdrant reported all 20,000 vectors indexed. Both modes use the same E5 queries, filters and top-10. | Six queries have Recall@10 1.00. The broadest query improved p50 from 5.89 to 4.11 ms while p95 increased from 7.09 to 16.00 ms. No consistent latency advantage is demonstrated. | [Commands, raw CSV, reference hits and configuration](benchmarks/README.md#w04--qdrant-hybrid-search). Exact bypass is a useful quality control. The graph remains physically present and filtered ANN can use a scan path. The current record therefore cannot isolate the effect of building and using the vector index as strongly as a matched two-collection experiment. |

Part II.B asks for an original query without an index and for creating and
applying the selected index. It does not state whether a forced scan or an
exact bypass on an already indexed collection is sufficient. The MongoDB
plan establishes actual scan versus index use, which supports the comparison.
For Qdrant, the conservative plan is to load or copy the same verified
embeddings into **two isolated collections**, keep payload indexes and all
other variables equal, verify zero versus nonzero indexed vector counts, run
the same filtered top-10 inputs with the same timing and correctness protocol,
and report both latency and recall. Keep the existing run as the exact
reference comparison. The production W04 adapter also filters on E5 model
version. The current benchmark archive contains a single model revision, so
the filter makes no difference to the eligible corpus, but adding it to the
new control would better match actual API planning.

The archived [before/after verification](benchmarks/verification.json)
confirms preserved application indexes, row/point counts, and Docker volumes.
Engine-only timings and project p95 end-to-end targets measure different things.

## Submission readiness

| Check | Finding and minimum corrective action |
|---|---|
| Architecture and modeling status | [Architecture overview](architecture/overview.md) and [system architecture](architecture/system-architecture.md) still call the stack and implemented integrations proposed. The architecture table says dataset, DDL and benchmarks are absent. [MongoDB model](modeling/mongodb-model.md), [vector model](modeling/vector-model.md), and [workloads](modeling/workloads.md#64-reproducibility-and-monitoring) also have stale implementation statements. Mark ingestion, B06 audit and the read features as implemented. Keep the application write flows and autonomous worker marked as pending. |
| Functional scope alignment | [Functional requirements](modeling/functional-requirements.md) describes favourites as places, and the [relational model](modeling/relational-model.md) limits them to POIs. Align both with the destination requirement. It also describes reviews primarily for POIs. Record that destination and POI reads already work and both need writes. Add explicit history read workload coverage. |
| Fresh checkout | The published baseline is `3bed52f`, and Git tracks the benchmark artifacts, schemas and ingestion but not the local FastAPI and Streamlit implementation files. The audit used the local tree and existing isolated volumes. The README documents installation, bootstrap, loader and both launch commands. Rehearse on an isolated fresh checkout or an unpacked draft submission with all expected files present. Record Python 3.12, E5 cache/network needs, and seeded demo UUIDs that match the actual dataset. |
| Mandatory-feature tests | No tests cover a profile API write, user-set preference persistence, destination favourites, user-facing activity history, or author-checked review CRUD. Add integration tests for each and a small UI end-to-end path. Cover idempotent favourites and durable rating refresh for both target types. |
| Final report | The benchmark report is genuine but only covers the experiments. Compile the assessment report with Part I models and justification, actual feedback and revisions, implemented API/UI flow and evidence, consistency/failure behavior, comparative performance, limitations, and the verified AI declaration. No feedback notes or student identifiers were inferred. |
| AI declaration | The current declaration reports AI help only through initial ingestion and understates actual implementation and test assistance. Update it with concrete contributions and team verification of the work. |
| Deadline and naming | The PDF gives **8 December 2026 at 23:59** and the literal convention **`ClassQ_Branch_xxxxxxx_yyyyyyy_zzzzzzz.ZIP`**. `ClassQ` is the class name, `Branch` is the MEI specialization track, and the remaining parts are student numbers. It specifies a 10% penalty per day of delay and an oral presentation in weeks 13â€“14. Confirm the group values, presentation slot and any platform-specific submission instructions. |

## Prioritized implementation and delivery plan

1. **Critical â€” restore the user-facing write scope.** Implement profile
   create/read/update and preference read/update. Add destination favourites
   with referential integrity and idempotent save/remove, keeping the existing
   POI preference signal. Add bounded activity history and a supported user
   interaction write. Give each flow a corresponding Streamlit control.
2. **Critical â€” complete both review targets.** Provide owner-checked create,
   edit and delete operations for destination and POI reviews, alongside
   the working reads. Validate an active user and target, write MongoDB first,
   enqueue the PostgreSQL rating refresh, and provide a demonstrated consumer
   or scoped execution path for that job. Verify eventual ratings on update
   and deletion and use B06 to cover missing refresh jobs. The generalized
   worker, unattended recovery and full account deletion can be scoped as
   follow-up if the minimum demo path handles failures and retries honestly.
3. **Critical â€” close the vector baseline evidence gap.** Add the isolated
   index-disabled control, or record the instructor's explicit acceptance of
   exact-versus-approximate on one indexed collection. Retain all existing
   evidence and explain any weak or mixed latency effect.
4. **Important â€” make the complete demo reproducible.** Connect the existing
   destination detail API to Streamlit. Add the missing tests and exercise W02,
   W04 and the W05 personalized branch from a fresh stack. Check all needed
   files are present in the submission snapshot, including the currently
   untracked API and frontend files.
5. **Critical â€” finish and submit the package.** Bring the architecture,
   models and AI declaration up to date. Collect actual Week 9 feedback and
   group metadata. Build the final report, assemble the correctly named ZIP,
   and inspect it for completeness, working local paths, and exclusion of
   credentials and generated bulk data. Confirm submission receipt and the
   presentation plan.

## Remaining risks and assumptions

- The absence of write routes, destination favourites, history UI/API and
  review management is confirmed from the current code. The required depth
  of full account deletion and the instructor's acceptance of index bypass
  versus physical index removal are not established by the PDF.
- An application-wide synchronization worker is absent. The offline ingestion
  code can process rating/vector jobs, and B06 can audit and enqueue repairs.
  Until a consumer is connected to user writes, these tools do not prove
  live projection convergence after a review edit.
- The PDF leaves technology choice and interface aesthetics open. A simple
  demonstration profile is compatible with the current PoC design. Production
  authentication, a distributed query engine and human-labeled vector search
  quality are optional extensions unless the instructor adds requirements.
- Submission existence outside the repository, group data, and actual Week 9
  attendance/feedback are unknown. Treat these as verification items, not
  evidence of non-attendance or of completed submission.
