# Milestone 3.3 benchmark evaluation

Measured on 3 December 2026 using Docker Desktop 27.2.0 on Windows 11,
an AMD Ryzen 7 5800H with 8 physical cores and 16 logical CPUs, and about
15.4 GiB of host memory reported by the runtime. Docker reported 16 logical
CPUs and 7.46 GiB of memory. E5 inference ran on the host CPU with
`OMP_NUM_THREADS=6`. The [environment record](environment.json) lists image
digests, source revision, exact generator arguments and the runner hash.

| Dataset component | Measured scale |
|---|---:|
| Destinations | 300 |
| POIs | 20,000 |
| Users | 50,000 |
| Reviews | 500,000 |
| Real E5 embeddings | 20,000 |
| Activity events | 0 |

Catalogue loading took 72.69 s and review loading with rating projection took
133.60 s. E5 projection took 104.24 s for the first 2,000 points and 543.84 s
to resume and reach 20,000. These preparation times are outside the query
samples.

## W03 · PostgreSQL/PostGIS radius search

The experiment copied 20,000 active POIs from the 300-destination catalogue
and queried the same rows around Porto (−8.61, 41.15). PostgreSQL reported
version 17.11 and PostGIS reported the 3.6 series. Each radius used 10 warm-ups
and 60 measured requests per variant. All paired queries returned the same
ordered 50 rows. Building the temporary GiST took **169.03 ms**.

| Radius | Matched POIs | Without GiST p50 / p95 (ms) | With GiST p50 / p95 (ms) | With-GiST access path |
|---:|---:|---:|---:|---|
| 2 km | 1,502 (7.51%) | 71.70 / 87.52 | 7.97 / 10.54 | Bitmap index and heap scans |
| 10 km | 2,000 (10.00%) | 68.86 / 85.00 | 8.11 / 9.64 | Bitmap index and heap scans |
| 25 km | 2,000 (10.00%) | 68.73 / 82.10 | 7.89 / 9.26 | Bitmap index and heap scans |
| 100 km | 6,000 (30.00%) | 63.57 / 73.11 | 18.35 / 21.30 | Index scan and incremental sort |
| 200 km | 8,000 (40.00%) | 63.85 / 69.70 | 18.38 / 32.23 | Index scan and incremental sort |

The baseline plans use sequential scans for all radii. The indexed p50
improved by roughly **3.5× to 9.0×**. The identical 10 km and 25 km candidate
counts reflect the generated cluster around Porto and the gaps between city
clusters. The broader radii show a different planner choice and a smaller
gain. The temporary relation isolates geography filtering and ordering.
The times exclude the parent-table join used to construct the copy.
[Raw timings](postgis-raw.csv) · [Summary](postgis-summary.csv) · [Execution plans](postgis.json)

## W02 · MongoDB latest reviews

MongoDB 8.0.34 served a collection of 500,000 reviews. Each target and variant
used five warm-ups and 40 measured requests. The compound index keys were
`target_type ASC, target_id ASC, created_at DESC, _id DESC`. Both variants
returned identical ordered IDs for each target.

| Target | Target reviews | Natural scan p50 / p95 (ms) | Compound index p50 / p95 (ms) | Documents / keys examined with index |
|---|---:|---:|---:|---:|
| Popular POI | 2,845 | 452.82 / 483.23 | 2.19 / 2.69 | 5 / 5 |
| Median POI | 15 | 443.65 / 494.70 | 2.46 / 2.80 | 5 / 5 |
| Rare POI | 1 | 443.12 / 485.77 | 2.54 / 2.80 | 1 / 1 |
| Popular destination | 5,768 | 443.27 / 488.57 | 2.64 / 3.03 | 5 / 5 |
| Median destination | 237 | 440.23 / 487.57 | 2.70 / 3.59 | 5 / 5 |
| Rare destination | 144 | 434.37 / 473.57 | 2.38 / 3.03 | 5 / 5 |

Each unindexed execution plan examined **500,000 documents and zero keys**,
using `COLLSCAN` and `SORT`. The compound plan used `IXSCAN` and `FETCH` and
avoided a separate sort. Its key ordering makes it possible to stop once
the requested page is filled. The indexed p50 was roughly **163× to 207×**
lower. The indexed explain samples reported 0 ms at MongoDB's millisecond
reporting granularity. This comparison measures a forced scan against an explicit indexed
path. It does not measure storage or write amplification, or application
latency for fetching the corresponding PostgreSQL record.
[Raw timings](mongodb-raw.csv) · [Summary](mongodb-summary.csv) · [Execution statistics and plans](mongodb.json)

## W04 · Qdrant hybrid search

Qdrant v1.16.3 reported **20,000 indexed, 384-dimensional vectors** at the
start of the run. The vectors and the six query embeddings used
`intfloat/multilingual-e5-small` at revision
`fd1525a9fd15316a2d503bf26ab031a61d056e98`. HNSW used `m=16`,
`ef_construct=100`, `full_scan_threshold=10` KiB, and
`indexing_threshold=1` KiB. Approximate queries requested `hnsw_ef=64`.
Each case and variant used 10 warm-ups and 80 timed requests.

| Query and filter | Candidates | Exact p50 / p95 (ms) | Approximate p50 / p95 (ms) | Recall@10 |
|---|---:|---:|---:|---:|
| Family beaches, Porto, 15 km, beach | 333 | 3.73 / 17.08 | 3.80 / 17.64 | 1.00 |
| Quiet museums, Porto, 35 km, museum | 334 | 3.48 / 10.78 | 4.05 / 13.44 | 1.00 |
| Traditional food, Lisboa, 300 km, all categories | 14,000 | 5.89 / 7.09 | 4.11 / 16.00 | 1.00 |
| Family parks, Lisboa, 12 km, park | 333 | 4.46 / 14.97 | 4.24 / 5.14 | 1.00 |
| Historic architecture, Coimbra, 100 km, monument | 668 | 3.73 / 4.48 | 3.70 / 15.55 | 1.00 |
| Sunset viewpoints, Funchal, 30 km, viewpoint | 333 | 3.47 / 10.39 | 3.78 / 15.83 | 1.00 |

For the broadest filter, approximate mode reduced median latency by about
**30%**, while its p95 was higher. Across the narrower filters, p50
differences were below 0.6 ms and the p95 varied by case. These measurements
show mixed latency at this scale. Recall@10 was **1.00** on all six exact
reference sets. That measures retrieval agreement on these queries, with no
human relevance labels and no evidence about other values of `hnsw_ef`.
[Raw timings](qdrant-raw.csv) · [Summary](qdrant-summary.csv) · [Filters, reference hits and configuration](qdrant.json) · [HNSW readiness](prepare-hnsw.json)

## Reproduction

Use a dedicated Docker Compose project with its own named volumes and loopback
ports. Configure the three credentials locally, start the services, then run
`./scripts/storage.ps1`. The measured project used the benchmark generator with
seed `3303` and UTC reference date `2026-12-03`. Activity events were set to zero.
They are outside W02, W03 and W04. The generator and the database version tags
are the same as those used by the rest of the project.

```powershell
$datasetArgs = @('--profile','benchmark','--seed','3303','--as-of','2026-12-03',
                 '--events','0','--batch-size','1000','--embedding-batch-size','64')
$out = 'docs/benchmarks'
$env:OMP_NUM_THREADS = '6'

python -m scripts.ingest @datasetArgs --phase catalog
python -m scripts.ingest @datasetArgs --phase reviews
python -m scripts.benchmarks inventory --output-dir "$out/before-w03-w02"
python -m scripts.benchmarks postgis --warmups 10 --runs 60 --radius 2000 --radius 10000 --radius 25000 --radius 100000 --radius 200000 --output-dir $out
python -m scripts.benchmarks mongodb --warmups 5 --runs 40 --output-dir $out
python -m scripts.benchmarks inventory --output-dir "$out/after-w03-w02"
python -m scripts.ingest @datasetArgs --phase vectors --vector-limit 2000
python -m scripts.ingest @datasetArgs --phase vectors --vector-limit 20000
python -m scripts.benchmarks prepare-hnsw --wait 240 --output-dir $out
python -m scripts.benchmarks inventory --output-dir "$out/before-w04"
python -m scripts.benchmarks qdrant --warmups 10 --runs 80 --top-k 10 --hnsw-ef 64 --output-dir $out
python -m scripts.benchmarks inventory --output-dir "$out/after-w04"
python -m scripts.ingest @datasetArgs --phase verify
```

The commands use the virtual environment's Python and an initialized stack.
Use a fresh output directory to keep the archived observations. The raw CSVs
contain one client elapsed time per timed request. The summary CSVs use the
sample median for p50 and the nearest-rank method for p95. Warm-ups and
diagnostic plans are outside the timed samples. Client timing includes sending
the request and fetching the result through the same driver for both variants.
Variants run serially in the listed order, with their own warm-up loops.

- **W03** queries the same session-local copy of active POIs twice, first
  without a spatial index and then with a GiST on `location`. The query is
  `ST_DWithin`, proximity ordering with a UUID tiebreaker, and a 50-row limit.
  The radius match count is measured separately from the page. A representative
  JSON `EXPLAIN (ANALYZE, BUFFERS)` is captured per case and variant.
  [PostgreSQL EXPLAIN documentation](https://www.postgresql.org/docs/17/using-explain.html)
- **W02** reads the latest five reviews with a timestamp and ID tiebreaker.
  It selects popular, median and rare targets separately for POIs and
  destinations, ordered by review count and stable target ID. It uses
  `$natural` for the scan and an explicit hint for the existing compound index.
  The JSON contains a representative `executionStats` document and winning
  plan per variant. [MongoDB hint documentation](https://www.mongodb.com/docs/manual/reference/method/cursor.hint/)
- **W04** uses the same E5 query vector, filters, and top-k for an exact request
  and an approximate request on one HNSW-indexed collection. Encoding is
  outside timing. Recall@10 is the number of approximate reference IDs also
  returned by the exact reference divided by the exact result size, up to 10.
  Result IDs and scores are in the JSON. Filtered requests can take a scan path
  when the optimizer judges it cheaper. Collection index readiness does not
  prove a particular query used graph traversal.
  [Qdrant indexing documentation](https://qdrant.tech/documentation/manage-data/indexing/)

The service calls are component measurements. The workload latency targets
in the project describe end-to-end requests. There is no concurrency load,
HTTP API, UI, quality annotation, or cold-cache protocol in these experiments.

## Correctness tests

`python -m unittest discover -s backend/tests -v` passed the six
generator tests with the database-only tests skipped. A second run with
`RUN_INGEST_INTEGRATION=1` and a fresh `JOBS_TEST_DATABASE` on a separate
test stack passed **all 10 tests**. This covered queue behavior, migration,
determinism, constraints and repeat ingestion. The 21.8 seconds reported
by the test runner are test execution time and are separate from the
performance samples. [Full test transcript](tests.txt)

## Data preservation and evidence checks

The experiments targeted the dedicated `tabdd-m33-20261203` project.
Neither SQL nor MongoDB required dropping a persistent index. W03 created a
GiST in its temporary session, and W02 used query hints on the original
collection. The [before](before-w03-w02/inventory.json) and
[after](after-w03-w02/inventory.json) snapshots match, including the
application GiST and the MongoDB compound index. The Qdrant collection's
[before](before-w04/inventory.json) and [after](after-w04/inventory.json)
snapshots also match, including point count, indexed-vector count, and
payload indexes. The original Docker volume inventory was preserved.
The benchmark project was stopped with its volumes retained.

The full post-run ingestion verification checked all 500,000 reviews,
catalogue relations, rating projections, and 20,000 vectors against the loaded
dataset. Separately, the CSV p50 and p95 values were recomputed from all
**2,040 measurement rows**, and Qdrant recall was recomputed from the exact
and approximate reference IDs.
[Dataset verification transcript](full-dataset-verification.txt) · [Evidence checks](verification.json)
