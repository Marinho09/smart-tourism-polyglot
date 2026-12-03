"""Reproduce the W03, W02 and W04 index comparisons against an initialized stack."""

import argparse
import csv
import json
import platform
from datetime import UTC, datetime
from math import ceil, isfinite
from pathlib import Path
from statistics import median
from time import monotonic, perf_counter, sleep

from database.vector import init as qdrant
from scripts.ingest import MODEL, MODEL_REVISION, configure, embedding_model, mongo_connect, pg_connect, setting

POSTGIS_RADIUS = """FROM radius_pois
                    CROSS JOIN (SELECT ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography AS center) q
                    WHERE ST_DWithin(location, q.center, %s)"""
POSTGIS_QUERY = ("SELECT id, name, ST_Distance(location, q.center) AS distance_m " + POSTGIS_RADIUS
                 + " ORDER BY location <-> q.center, id LIMIT 50")
REVIEW_SORT = {"created_at": -1, "_id": -1}
SEARCH_CASES = (
    ("Praias tranquilas e passeios em família perto do Porto", "beach", -8.61, 41.15, 15000),
    ("Quiet museums and local history near Porto", "museum", -8.61, 41.15, 35000),
    ("Traditional Portuguese food and a relaxed lunch", None, -9.14, 38.72, 300000),
    ("Parques com sombra e atividades para crianças", "park", -9.14, 38.72, 12000),
    ("Historic architecture and guided cultural walks", "monument", -8.43, 40.21, 100000),
    ("Miradouros calmos e fotografia ao pôr do sol", "viewpoint", -16.91, 32.65, 30000),
)


def summary(samples):
    ordered = sorted(samples)
    return {"runs": len(ordered), "median_ms": median(ordered), "p95_ms": ordered[ceil(.95 * len(ordered)) - 1]}


def measure(operation, warmups, runs):
    for _ in range(warmups):
        operation()
    samples = []
    for _ in range(runs):
        start = perf_counter()
        operation()
        samples.append((perf_counter() - start) * 1000)
    return {**summary(samples), "samples_ms": samples}


def postgis(args):
    with pg_connect() as pg:
        pg.execute("""CREATE TEMP TABLE radius_pois AS
                      SELECT p.id, p.name, p.location FROM points_of_interest p JOIN destinations d ON d.id = p.destination_id
                      WHERE p.deleted_at IS NULL AND d.deleted_at IS NULL""")
        count, = pg.execute("SELECT count(*) FROM radius_pois").fetchone()
        if not count:
            raise RuntimeError("Import active POIs before running W03.")
        cases = [(args.lon, args.lat, radius) for radius in (args.radius or [2000, 25000, 200000])]
        results = [{"case": f"radius_{radius:g}m", "lon": lon, "lat": lat, "radius_m": radius}
                   for lon, lat, radius in cases]
        baseline_ids = []
        index_ms = None
        for indexed in (False, True):
            if indexed:
                start = perf_counter()
                pg.execute("CREATE INDEX radius_pois_gist ON radius_pois USING gist(location)")
                index_ms = (perf_counter() - start) * 1000
            pg.execute("ANALYZE radius_pois")
            for i, params in enumerate(cases):
                def query():
                    return pg.execute(POSTGIS_QUERY, params).fetchall()

                rows = query()
                if indexed and rows != baseline_ids[i]:
                    raise RuntimeError("W03 variants returned different rows.")
                if not indexed:
                    baseline_ids.append(rows)
                    matches, = pg.execute("SELECT count(*) " + POSTGIS_RADIUS, params).fetchone()
                    results[i]["matches"] = matches
                    results[i]["selectivity"] = matches / count
                plan = pg.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + POSTGIS_QUERY, params).fetchone()[0][0]
                results[i]["returned"] = len(rows)
                results[i]["with_gist" if indexed else "without_gist"] = {
                    **measure(query, args.warmups, args.runs), "explain": plan,
                }
        return {"active_pois": count, "gist_build_ms": index_ms, "cases": results,
                "version": pg.info.server_version, "postgis": pg.execute("SELECT PostGIS_Version()").fetchone()[0]}


def mongo_reviews(args):
    with mongo_connect() as client:
        db = client[setting("MONGO_APP_DATABASE", "smart_tourism")]
        reviews = db.reviews
        groups = list(reviews.aggregate([
            {"$group": {"_id": {"target_type": "$target_type", "target_id": "$target_id"}, "count": {"$sum": 1}}},
            {"$sort": {"count": -1, "_id.target_type": 1, "_id.target_id": 1}},
        ], allowDiskUse=True))
        if not groups:
            raise RuntimeError("Import reviews before running W02.")
        results = []
        targets = {}
        for kind in ("poi", "destination"):
            group = [row for row in groups if row["_id"]["target_type"] == kind]
            for label, i in (("popular", 0), ("median", len(group) // 2), ("rare", len(group) - 1)):
                if group:
                    targets.setdefault((kind, group[i]["_id"]["target_id"]), (label, group[i]))
        for (kind, _), (label, target) in targets.items():
            row = {"case": f"{kind}_{label}", "target": target["_id"], "target_reviews": target["count"]}
            baseline_ids = None
            for label, hint in (("natural_scan", {"$natural": 1}), ("compound_index", "reviews_by_target_recent")):
                command = {"find": "reviews", "filter": target["_id"], "sort": REVIEW_SORT, "limit": 5,
                           "hint": hint, "projection": {"rating": 1, "comment": 1, "created_at": 1, "user_id": 1, "language": 1}}

                def query():
                    return db.command(command)["cursor"]["firstBatch"]

                ids = [doc["_id"] for doc in query()]
                if baseline_ids is not None and ids != baseline_ids:
                    raise RuntimeError("W02 variants returned different review IDs.")
                baseline_ids = ids
                plan = db.command("explain", command, verbosity="executionStats")
                row[label] = {**measure(query, args.warmups, args.runs),
                              "winning_plan": plan["queryPlanner"]["winningPlan"],
                              "execution_stats": plan["executionStats"]}
            results.append(row)
        return {"total_reviews": reviews.count_documents({}), "version": client.server_info()["version"],
                "review_indexes": reviews.index_information(), "cases": results}


def point_count(filters=None):
    body = {"exact": True}
    if filters:
        body["filter"] = filters
    return qdrant.request("POST", qdrant.COLLECTION + "/points/count", body)["count"]


def hnsw_info(wait_seconds):
    deadline = monotonic() + wait_seconds
    while True:
        info = qdrant.request("GET", qdrant.COLLECTION)
        count = point_count()
        if not count:
            raise RuntimeError("Import vectors before checking HNSW readiness.")
        hnsw = info["config"]["hnsw_config"]
        indexed = info["indexed_vectors_count"]
        if hnsw["m"] > 0 and indexed >= count and info["status"] == "green":
            return {"points": count, "indexed_vectors": indexed, "hnsw_config": hnsw,
                    "optimizer_config": info["config"]["optimizer_config"], "status": info["status"]}
        if monotonic() >= deadline:
            raise RuntimeError(f"HNSW not ready: {indexed}/{count} indexed, status={info['status']}. "
                               "Run prepare-hnsw on the experiment stack and retry.")
        sleep(1)


def prepare_hnsw(args):
    qdrant.verify_schema()
    before = qdrant.request("GET", qdrant.COLLECTION)["config"]
    changes = {
        "hnsw_config": {"m": args.m, "ef_construct": args.ef_construct, "full_scan_threshold": 10},
        "optimizers_config": {"indexing_threshold": args.indexing_threshold},
    }
    if (any(before["hnsw_config"][key] != value for key, value in changes["hnsw_config"].items())
            or before["optimizer_config"]["indexing_threshold"] != args.indexing_threshold):
        qdrant.request("PATCH", qdrant.COLLECTION, changes)
    if not point_count():
        return {"points": 0, "configured": changes, "status": "awaiting_vectors"}
    return hnsw_info(args.wait)


def vector_search(args):
    qdrant.verify_schema()
    report = hnsw_info(args.wait)
    model = embedding_model()
    embeddings = model.encode(["query: " + case[0] for case in SEARCH_CASES], normalize_embeddings=True).tolist()
    with pg_connect() as pg:
        categories = dict(pg.execute("SELECT slug, id FROM categories"))
    results = []
    for (text, slug, lon, lat, radius), embedding in zip(SEARCH_CASES, embeddings, strict=True):
        filters = {"must": [{"key": "location", "geo_radius": {"center": {"lon": lon, "lat": lat}, "radius": radius}}]}
        if slug:
            filters["must"].append({"key": "category_id", "match": {"value": categories[slug]}})
        matches = point_count(filters)
        row = {"case": f"query_{len(results) + 1}", "query": text, "filter": filters, "category_slug": slug, "candidates": matches,
               "selectivity": matches / report["points"]}
        if not matches:
            row["skipped"] = "No matching vectors"
            results.append(row)
            continue
        ids = {}
        for exact in (True, False):
            label = "exact" if exact else "approximate"
            body = {"query": embedding, "filter": filters, "limit": args.top_k,
                    "params": {"exact": exact, **({} if exact else {"hnsw_ef": args.hnsw_ef})}}

            def query():
                return qdrant.request("POST", qdrant.COLLECTION + "/points/query", body)["points"]

            reference = query()
            ids[label] = {point["id"] for point in reference}
            row[label] = {**measure(query, args.warmups, args.runs), "reference_hits": reference}
        if not ids["exact"]:
            raise RuntimeError("Exact search returned no points despite nonempty candidates.")
        row["recall_at_k"] = len(ids["exact"] & ids["approximate"]) / len(ids["exact"])
        results.append(row)
    if all("skipped" in row for row in results):
        raise RuntimeError("No W04 inputs match this dataset.")
    return {**report, "vector_size": qdrant.VECTOR_CONFIG["size"], "model": MODEL, "revision": MODEL_REVISION,
            "top_k": args.top_k, "hnsw_ef": args.hnsw_ef, "cases": results}


VARIANTS = {
    "postgis": ("without_gist", "with_gist"),
    "mongodb": ("natural_scan", "compound_index"),
    "qdrant": ("exact", "approximate"),
}


def export_report(report, directory):
    directory.mkdir(parents=True, exist_ok=True)
    engine = report["command"]
    variants = VARIANTS.get(engine, ())
    raw = []
    aggregates = []
    for case in report.get("cases", ()):
        for variant in variants:
            if variant not in case:
                continue
            result = case[variant]
            key = {"case": case["case"], "variant": variant}
            raw.extend({**key, "run": i, "elapsed_ms": elapsed}
                       for i, elapsed in enumerate(result["samples_ms"], start=1))
            stats = result.get("execution_stats", {})
            explain = result.get("explain", {})
            aggregates.append({
                **key, "runs": result["runs"], "p50_ms": result["median_ms"], "p95_ms": result["p95_ms"],
                "candidates": case.get("matches", case.get("target_reviews", case.get("candidates"))),
                "returned": case.get("returned", stats.get("nReturned", len(result.get("reference_hits", ())))),
                "selectivity": case.get("selectivity"),
                "recall_at_k": 1.0 if variant == "exact" else case.get("recall_at_k"),
                "docs_examined": stats.get("totalDocsExamined"), "keys_examined": stats.get("totalKeysExamined"),
                "server_execution_ms": explain.get("Execution Time", stats.get("executionTimeMillis")),
            })
    for suffix, rows in (("raw", raw), ("summary", aggregates)):
        if rows:
            with (directory / f"{engine}-{suffix}.csv").open("w", encoding="utf-8", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    serialized = json.dumps(report, indent=2, default=str, ensure_ascii=False)
    (directory / f"{engine}.json").write_text(serialized + "\n", encoding="utf-8")


def inventory(_args):
    with pg_connect() as pg, mongo_connect() as mongo:
        db = mongo[setting("MONGO_APP_DATABASE", "smart_tourism")]
        table_names = ("destinations", "categories", "points_of_interest", "users", "favorites",
                       "user_preferences", "background_jobs")
        counts = {table: pg.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in table_names}
        definitions = dict(pg.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' ORDER BY indexname"
        ))
        info = qdrant.request("GET", qdrant.COLLECTION)
        return {
            "postgresql": {"rows": counts, "indexes": definitions},
            "mongodb": {
                name: {"documents": db[name].count_documents({}), "indexes": db[name].index_information()}
                for name in ("reviews", "activity_events")
            },
            "qdrant": {
                "points": point_count(),
                "e5_revision_points": point_count({"must": [{
                    "key": "model_version", "match": {"value": f"multilingual-e5-small@{MODEL_REVISION}"},
                }]}),
                "indexed_vectors": info["indexed_vectors_count"], "config": info["config"],
                "payload_indexes": {field: details["data_type"] for field, details in info["payload_schema"].items()},
            },
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("postgis", "mongodb", "qdrant", "prepare-hnsw", "inventory"):
        command = commands.add_parser(name)
        command.add_argument("--output-dir", type=Path)
        if name in VARIANTS:
            command.add_argument("--warmups", type=int, default=3)
            command.add_argument("--runs", type=int, default=20)
        if name in {"qdrant", "prepare-hnsw"}:
            command.add_argument("--wait", type=float, default=120)
        if name == "postgis":
            command.add_argument("--lon", type=float, default=-8.61)
            command.add_argument("--lat", type=float, default=41.15)
            command.add_argument("--radius", type=float, action="append")
        if name == "qdrant":
            command.add_argument("--top-k", type=int, default=10)
            command.add_argument("--hnsw-ef", type=int, default=64)
        if name == "prepare-hnsw":
            command.add_argument("--m", type=int, default=16)
            command.add_argument("--ef-construct", type=int, default=100)
            command.add_argument("--indexing-threshold", type=int, default=1)
    args = parser.parse_args()
    for key in ("runs", "top_k", "hnsw_ef", "m", "ef_construct", "indexing_threshold"):
        if hasattr(args, key) and getattr(args, key) <= 0:
            parser.error(f"--{key.replace('_', '-')} must be positive")
    wait = getattr(args, "wait", 0)
    if getattr(args, "warmups", 0) < 0 or not isfinite(wait) or wait < 0:
        parser.error("--warmups and --wait must be nonnegative")
    if args.command == "postgis" and (not -180 <= args.lon <= 180 or not -90 <= args.lat <= 90
                                     or any(not 0 < radius < float("inf") for radius in args.radius or ())):
        parser.error("Provide valid coordinates and positive finite radii.")
    try:
        configure()
        handlers = {"postgis": postgis, "mongodb": mongo_reviews, "qdrant": vector_search,
                    "prepare-hnsw": prepare_hnsw, "inventory": inventory}
        report = {"command": args.command, "host": platform.platform(), "python": platform.python_version(),
                  "recorded_at_utc": datetime.now(UTC).isoformat(), "parameters": vars(args),
                  **handlers[args.command](args)}
        if args.output_dir:
            export_report(report, args.output_dir)
            print(f"Wrote {args.command} evidence to {args.output_dir}")
        else:
            print(json.dumps(report, indent=2, default=str, ensure_ascii=False))
    except Exception as error:
        parser.exit(1, f"Benchmark failed: {error}\n")
