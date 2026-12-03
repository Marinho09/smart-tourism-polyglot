"""Load or verify the synthetic tourism dataset across the local Compose services."""

import argparse
import os
from contextlib import ExitStack
from datetime import UTC, date, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from itertools import batched
from math import isclose, isfinite
from pathlib import Path
from time import perf_counter

import psycopg
from bson import ObjectId
from dotenv import load_dotenv
from pymongo import MongoClient, UpdateOne

from database.vector import init as qdrant
from backend.app.embeddings import MODEL, MODEL_REVISION, MODEL_VERSION, embedding_model
from scripts import background_jobs as jobs
from scripts.tourism_data import CATEGORIES, DEMO_EDITIONS, ENTITIES, PROFILES, Dataset

TEMPLATE = "v1"
PHASES = ("catalog", "reviews", "events", "vectors", "verify")
TARGET_TABLES = {"destination": ("destinations", "destinations"), "poi": ("points_of_interest", "pois")}
VECTOR_JOB = "UPSERT_POI_VECTOR"
RATING_JOB = "REFRESH_RATING"
POINT = "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography"
DEMO_DATABASES = {"classic": "smart_tourism_demo", "editorial": "smart_tourism_editorial"}


def catalog(pg, data, batch_size):
    with pg.transaction(), pg.cursor() as cursor:
        known_slugs = {row[0] for row in cursor.execute("SELECT slug FROM categories")}
        cursor.executemany("INSERT INTO categories(slug, name) VALUES (%s, %s) ON CONFLICT (slug) DO NOTHING",
                           [(slug, label) for slug, label, *_ in CATEGORIES if slug not in known_slugs])
        category_ids = categories(pg)
        imports = (
            (f"""INSERT INTO destinations(id, name, description, region, country_code, center_location, created_at, updated_at)
                 SELECT id, name, description, region, 'PT', location, stamp, stamp
                 FROM (VALUES (%s::uuid, %s, %s, %s, {POINT}, %s::timestamptz))
                 AS input(id, name, description, region, location, stamp)
                 ON CONFLICT (id) DO NOTHING""", data.destinations()),
            ("""INSERT INTO users(id, display_name, email, created_at, updated_at)
                SELECT id, name, email, stamp, stamp
                FROM (VALUES (%s::uuid, %s, %s, %s::timestamptz)) AS input(id, name, email, stamp)
                ON CONFLICT (id) DO NOTHING""", data.users()),
        )
        for statement, rows in imports:
            for batch in batched(rows, batch_size):
                cursor.executemany(statement, batch)
        for batch in batched(data.pois(category_ids), batch_size):
            cursor.executemany(
                f"""INSERT INTO points_of_interest(id, destination_id, category_id, name, description, location, created_at, updated_at)
                    SELECT id, destination, category, name, description, location, stamp, stamp
                    FROM (VALUES (%s::uuid, %s::uuid, %s::smallint, %s, %s, {POINT}, %s::timestamptz))
                    AS input(id, destination, category, name, description, location, stamp)
                    ON CONFLICT (id) DO NOTHING RETURNING id""", batch, returning=True,
            )
            inserted = []
            while True:
                inserted.extend(row[0] for row in cursor)
                if not cursor.nextset():
                    break
            jobs.enqueue(cursor, VECTOR_JOB, "poi", inserted)
        associations = (
            ("""INSERT INTO user_preferences(user_id, category_id, created_at)
                VALUES (%s, %s, %s) ON CONFLICT (user_id, category_id) DO NOTHING""",
             data.preferences(category_ids)),
            ("""INSERT INTO favorites(user_id, poi_id, created_at)
                VALUES (%s, %s, %s) ON CONFLICT (user_id, poi_id) DO NOTHING""", data.favorites()),
        )
        for statement, rows in associations:
            for batch in batched(rows, batch_size):
                cursor.executemany(statement, batch)
        if data.profile == "demo":
            for batch in batched(data.destination_favorites(), batch_size):
                cursor.executemany(
                    """INSERT INTO destination_favorites(user_id, destination_id, created_at)
                       VALUES (%s, %s, %s) ON CONFLICT (user_id, destination_id) DO NOTHING""",
                    batch,
                )


def categories(pg):
    rows = dict(pg.execute("SELECT slug, id FROM categories WHERE slug = ANY(%s)",
                           ([category[0] for category in CATEGORIES],)).fetchall())
    return {slug: rows[slug] for slug, *_ in CATEGORIES}


def ensure_active(pg, data, batch_size):
    for entity, table, condition in (
        ("destinations", "destinations", "deleted_at IS NULL"),
        ("pois", "points_of_interest", "deleted_at IS NULL"),
        ("users", "users", "status = 'active'"),
    ):
        for ids in batched(data.ids[entity], batch_size):
            count, = pg.execute(f"SELECT count(*) FROM {table} WHERE id = ANY(%s) AND {condition}",
                                (list(ids),)).fetchone()
            if count != len(ids):
                raise RuntimeError(f"Missing or inactive dataset {entity}. Run catalog on the intended dataset first.")


def documents(data, entity):
    prefix = data.document_prefix(entity)
    for i, doc in enumerate(getattr(data, entity)()):
        yield {"_id": ObjectId(prefix + i.to_bytes(4, "big")), **doc}


def ingest_documents(collection, data, entity, batch_size):
    for batch in batched(documents(data, entity), batch_size):
        collection.bulk_write([
            UpdateOne({"_id": doc["_id"]}, {"$setOnInsert": {key: value for key, value in doc.items() if key != "_id"}},
                      upsert=True)
            for doc in batch
        ], ordered=False)


def rating_batch(pg, reviews, target_type, table, ids):
    aggregates = {
        row["_id"]: (row["count"], (Decimal(row["total"]) / row["count"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP))
        for row in reviews.aggregate([
            {"$match": {"target_type": target_type, "target_id": {"$in": list(map(str, ids))}}},
            {"$group": {"_id": "$target_id", "count": {"$sum": 1}, "total": {"$sum": "$rating"}}},
        ])
    }
    return [
        (identifier, (count, average), aggregates.get(str(identifier), (0, None)), updated)
        for identifier, count, average, updated in pg.execute(
            f"SELECT id, rating_count, rating_average, ratings_updated_at FROM {table} WHERE id = ANY(%s)",
            (list(ids),),
        )
    ]


def target_batches(data, batch_size):
    for target_type, (table, entity) in TARGET_TABLES.items():
        for ids in batched(data.ids[entity], batch_size):
            yield target_type, table, ids


def project_ratings(pg, reviews, data, batch_size):
    for target_type, table, ids in target_batches(data, batch_size):
        complete_ids = jobs.targets(pg, RATING_JOB, target_type, ids, "completed")
        rows = rating_batch(pg, reviews, target_type, table, ids)
        repairs = {identifier for identifier, current, expected, updated in rows
                   if current != expected or updated is None or identifier not in complete_ids}
        if repairs:
            with pg.transaction(), pg.cursor() as cursor:
                jobs.enqueue(cursor, RATING_JOB, target_type, repairs)
        with pg.transaction(), pg.cursor() as cursor:
            jobs.lock_targets(cursor, target_type, ids)
            claimed = jobs.claim(cursor, RATING_JOB, target_type, ids)
            if not claimed:
                continue
            rows = rating_batch(pg, reviews, target_type, table, claimed)
            changes = [(count, average, identifier) for identifier, current, (count, average), updated in rows
                       if current != (count, average) or updated is None]
            cursor.executemany(
                f"""UPDATE {table} SET rating_count = %s, rating_average = %s, ratings_updated_at = now()
                    WHERE id = %s""", changes,
            )
            jobs.complete(cursor, claimed)


def vector_inputs(pg, ids):
    rows = pg.execute(
        """SELECT poi.id, poi.destination_id, poi.category_id, ST_X(poi.location::geometry),
                  ST_Y(poi.location::geometry), poi.name, c.name, poi.description
           FROM points_of_interest poi JOIN destinations d ON d.id = poi.destination_id
           JOIN categories c ON c.id = poi.category_id
           WHERE poi.id = ANY(%s) AND poi.deleted_at IS NULL AND d.deleted_at IS NULL""",
        (list(ids),),
    ).fetchall()
    if len(rows) != len(ids):
        raise RuntimeError("Cannot project a missing POI or a POI with a deleted parent.")
    inputs = []
    for identifier, destination, category, lon, lat, name, label, description in rows:
        name, label, description = (" ".join((field or "").split()) for field in (name, label, description))
        text = f"{TEMPLATE}\nname: {name}\ncategory: {label}\ndescription: {description}"
        payload = {
            "poi_id": str(identifier), "destination_id": str(destination), "category_id": category,
            "location": {"lat": lat, "lon": lon}, "content_hash": sha256(text.encode("utf-8")).hexdigest(),
            "model_version": MODEL_VERSION, "text_template_version": TEMPLATE,
        }
        inputs.append((identifier, "passage: " + text, payload))
    return inputs


def retrieve_vectors(ids):
    points = qdrant.request("POST", qdrant.COLLECTION + "/points", {
        "ids": list(map(str, ids)), "with_payload": True, "with_vector": True,
    })
    return {point["id"]: point for point in points}


def valid_vector(vector):
    return (isinstance(vector, list) and len(vector) == qdrant.VECTOR_CONFIG["size"]
            and all(isinstance(value, (int, float)) and isfinite(value) for value in vector)
            and isclose(sum(value * value for value in vector), 1.0, abs_tol=0.001))


def needs_vector(point, payload):
    return (point is None or point.get("payload") != payload
            or type(point["payload"]["category_id"]) is not int
            or not valid_vector(point.get("vector")))


def project_vectors(pg, data, batch_size, embedding_batch_size, vector_limit=None):
    model = None
    poi_ids = data.ids["pois"][:vector_limit]
    processed = 0
    for ids in batched(poi_ids, batch_size):
        inputs = vector_inputs(pg, ids)
        existing = retrieve_vectors(ids)
        completed = jobs.targets(pg, VECTOR_JOB, "poi", ids, "completed")
        repairs = [identifier for identifier, _, payload in inputs
                   if needs_vector(existing.get(str(identifier)), payload) or identifier not in completed]
        if repairs:
            with pg.transaction(), pg.cursor() as cursor:
                jobs.enqueue(cursor, VECTOR_JOB, "poi", repairs)
        pending = jobs.targets(pg, VECTOR_JOB, "poi", ids, "pending")
        for batch in batched(sorted(pending), embedding_batch_size):
            with pg.transaction(), pg.cursor() as cursor:
                jobs.lock_targets(cursor, "poi", batch)
                claimed = jobs.claim(cursor, VECTOR_JOB, "poi", batch)
                if not claimed:
                    continue
                current = retrieve_vectors(claimed)
                changes = [(identifier, text, payload) for identifier, text, payload in vector_inputs(pg, claimed)
                           if needs_vector(current.get(str(identifier)), payload)]
                if changes:
                    if model is None:
                        model = embedding_model()
                    vectors = model.encode([row[1] for row in changes], batch_size=embedding_batch_size,
                                           normalize_embeddings=True, show_progress_bar=False).tolist()
                    points = []
                    for (identifier, _, payload), vector in zip(changes, vectors, strict=True):
                        if not valid_vector(vector):
                            raise RuntimeError(f"E5 produced an invalid vector for {identifier}")
                        points.append({"id": str(identifier), "vector": vector, "payload": payload})
                    result = qdrant.request("PUT", qdrant.COLLECTION + "/points?wait=true", {"points": points})
                    if result["status"] != "completed":
                        raise RuntimeError(f"Qdrant upsert did not complete: {result['status']}")
                jobs.complete(cursor, claimed)
        processed += len(ids)
        if len(poi_ids) > batch_size:
            print(f"Checked {processed:,}/{len(poi_ids):,} POI vectors.", flush=True)


def verify_documents(collection, data, entity, batch_size):
    for batch in batched(documents(data, entity), batch_size):
        expected = {doc["_id"]: doc for doc in batch}
        actual = {doc["_id"]: doc for doc in collection.find({"_id": {"$in": list(expected)}})}
        if actual != expected:
            bad = next(identifier for identifier, doc in expected.items() if actual.get(identifier) != doc)
            raise RuntimeError(f"Missing or inconsistent {entity} document {bad}")


def verify(pg, mongo, data, batch_size):
    category_ids = categories(pg)
    if data.is_editorial:
        for batch in batched(data.pois(category_ids), batch_size):
            expected = {row[0]: row[1:7] for row in batch}
            actual = {
                row[0]: row[1:] for row in pg.execute(
                    """SELECT id, destination_id, category_id, name, description,
                              ST_X(location::geometry), ST_Y(location::geometry)
                       FROM points_of_interest WHERE id = ANY(%s)""",
                    (list(expected),),
                )
            }
            if actual != expected:
                raise RuntimeError("Stored editorial POIs differ from the deterministic catalogue.")
    for table, field, rows in (
        ("user_preferences", "category_id", data.preferences(category_ids)),
        ("favorites", "poi_id", data.favorites()),
    ):
        for users, batch in zip(
            batched(data.ids["users"], batch_size),
            batched(rows, batch_size * (2 if table == "user_preferences" else min(3, data.sizes["pois"]))),
            strict=True,
        ):
            expected = {(user, target) for user, target, _ in batch}
            actual = set(pg.execute(
                f"SELECT user_id, {field} FROM {table} WHERE user_id = ANY(%s)", (list(users),),
            ))
            if actual != expected:
                raise RuntimeError(f"Inconsistent PostgreSQL dataset associations in {table}")
    if data.profile == "demo":
        saved = set(pg.execute(
            "SELECT user_id, destination_id FROM destination_favorites WHERE user_id = ANY(%s)",
            (list(data.ids["users"]),),
        ))
        expected = {(user, destination) for user, destination, _ in data.destination_favorites()}
        if not expected <= saved:
            raise RuntimeError("Missing seeded destination favourites.")
        print(f"  destination favorites: {len(expected):,}")
    for entity, collection in (("reviews", mongo.reviews), ("events", mongo.activity_events)):
        verify_documents(collection, data, entity, batch_size)
    for target_type, table, ids in target_batches(data, batch_size):
        rows = rating_batch(pg, mongo.reviews, target_type, table, ids)
        for identifier, current, expected, updated in rows:
            if current != expected or updated is None:
                raise RuntimeError(f"Rating projection differs from MongoDB for {table}/{identifier}")
    for ids in batched(data.ids["pois"], batch_size):
        points = retrieve_vectors(ids)
        for identifier, _, payload in vector_inputs(pg, ids):
            if needs_vector(points.get(str(identifier)), payload):
                raise RuntimeError(f"Missing or inconsistent vector/payload for POI {identifier}")
    for kind, target_type, entity in (
        (VECTOR_JOB, "poi", "pois"),
        (RATING_JOB, "poi", "pois"),
        (RATING_JOB, "destination", "destinations"),
    ):
        for ids in batched(data.ids[entity], batch_size):
            if jobs.targets(pg, kind, target_type, ids, "completed") != set(ids):
                raise RuntimeError(f"Missing or incomplete {kind} jobs for {target_type}")
    for name in ENTITIES:
        print(f"  {name}: {data.sizes[name]:,}")
    print(f"  embeddings: {data.sizes['pois']:,}")


def setting(name, default):
    return os.getenv(name) or default


def pg_connect():
    return psycopg.connect(
        host="127.0.0.1", port=setting("POSTGRES_PORT", "5432"),
        dbname=setting("POSTGRES_DB", "smart_tourism"),
        user=setting("POSTGRES_USER", "tourism_admin"), password=os.environ["POSTGRES_PASSWORD"],
        autocommit=True, connect_timeout=10,
    )


def mongo_connect():
    return MongoClient(
        host="127.0.0.1", port=int(setting("MONGO_PORT", "27017")),
        username=setting("MONGO_INITDB_ROOT_USERNAME", "tourism_admin"),
        password=os.environ["MONGO_INITDB_ROOT_PASSWORD"], authSource="admin",
        serverSelectionTimeoutMS=10_000, tz_aware=True,
    )


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, default="small")
    parser.add_argument("--demo-edition", choices=DEMO_EDITIONS, default="editorial")
    parser.add_argument("--phase", choices=(*PHASES, "all"), default="all")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date(2026, 12, 3))
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--embedding-batch-size", type=int, default=16)
    parser.add_argument("--vector-limit", type=int, help="Project a resumable POI prefix in the vectors phase")
    for entity in ENTITIES:
        parser.add_argument("--" + entity, type=int)
    args = parser.parse_args()
    sizes = {entity: getattr(args, entity) if getattr(args, entity) is not None else default
             for entity, default in zip(ENTITIES, PROFILES[args.profile], strict=True)}
    if any(sizes[entity] < 1 for entity in ("destinations", "pois", "users")):
        parser.error("destinations, pois and users must be positive")
    if args.profile == "demo" and sizes["destinations"] != PROFILES["demo"][0]:
        parser.error("The demo profile uses its 40 named zones. Omit --destinations for demo.")
    if args.profile == "demo" and args.demo_edition == "editorial" and sizes["pois"] != PROFILES["demo"][1]:
        parser.error("The editorial catalogue is curated for 400 POIs. Omit --pois.")
    if any(not 0 <= sizes[entity] <= 2**32 for entity in ("reviews", "events")):
        parser.error("reviews and events must be between 0 and 2^32")
    if not 1 <= args.batch_size <= 1000 or not 1 <= args.embedding_batch_size <= 128:
        parser.error("batch size must be 1–1,000 and embedding batch size 1–128")
    if args.vector_limit is not None and (args.phase != "vectors" or not 1 <= args.vector_limit <= sizes["pois"]):
        parser.error("--vector-limit requires --phase vectors and a value between 1 and the POI count")
    anchor = datetime.combine(args.as_of, time.min, tzinfo=UTC)
    age = (datetime.now(UTC) - anchor).days
    if not 0 <= age < 305:
        parser.error("--as-of must be a UTC date in the past 305 days so events stay within TTL")
    return parser, args, Dataset(args.profile, args.seed, anchor, sizes, args.demo_edition)


def configure():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", interpolate=False)
    os.environ["QDRANT_URL"] = setting("QDRANT_URL", f"http://127.0.0.1:{setting('QDRANT_HTTP_PORT', '6333')}")


def ensure_demo_configuration(data):
    database = DEMO_DATABASES[data.demo_edition]
    if (
        setting("POSTGRES_DB", "") != database or setting("MONGO_APP_DATABASE", "") != database
        or setting("POSTGRES_PORT", "5432") == "5432" or setting("MONGO_PORT", "27017") == "27017"
        or setting("QDRANT_HTTP_PORT", "6333") == "6333"
        or setting("QDRANT_URL", "").rstrip("/") != f"http://127.0.0.1:{setting('QDRANT_HTTP_PORT', '6333')}"
    ):
        raise RuntimeError(f"Use scripts/demo.ps1 -Edition {data.demo_edition} to target the isolated databases.")


def run(args, data, *, require_new=False):
    configure()
    if data.profile == "demo":
        ensure_demo_configuration(data)
    started = perf_counter()
    timings = {}
    phases = PHASES if args.phase == "all" else (args.phase,)
    print(f"Dataset {data.profile} / seed {data.seed} / {data.anchor.date()} / {data.namespace}", flush=True)
    with ExitStack() as stack:
        pg = stack.enter_context(pg_connect())
        locked, = pg.execute("SELECT pg_try_advisory_lock(384202603)").fetchone()
        if not locked:
            raise RuntimeError("Another tourism ingestion or verification is running.")
        if data.profile == "demo" and pg.execute(
            "SELECT EXISTS (SELECT 1 FROM destinations WHERE id <> ALL(%s))",
            (list(data.ids["destinations"]),),
        ).fetchone()[0]:
            raise RuntimeError("The demo database contains a different catalogue. Keep it and use separate volumes.")
        if require_new:
            for ids in batched(data.ids["destinations"], args.batch_size):
                if pg.execute("SELECT EXISTS (SELECT 1 FROM destinations WHERE id = ANY(%s))",
                              (list(ids),)).fetchone()[0]:
                    raise RuntimeError("Ingestion timing requires a new dataset. Choose a different --seed.")
        if pg.execute("SELECT to_regclass('public.background_jobs_pending_uniq')").fetchone()[0] is None:
            raise RuntimeError("Apply PostgreSQL migration 001_pending_jobs.sql before ingestion.")
        if pg.execute("SELECT EXISTS (SELECT 1 FROM destinations WHERE description LIKE %s)",
                      ("Roteiro sintético de %.",)).fetchone()[0]:
            raise RuntimeError("Legacy tourism fixtures found. Use an isolated Compose project for dataset v2.")
        if set(phases) & {"reviews", "events", "verify"}:
            client = stack.enter_context(mongo_connect())
            mongo = client[setting("MONGO_APP_DATABASE", "smart_tourism")]
            if not {"reviews", "activity_events"}.issubset(mongo.list_collection_names()):
                raise RuntimeError("Initialize MongoDB and Qdrant with scripts/storage.ps1 first.")
        if "vectors" in phases or "verify" in phases:
            qdrant.verify_schema()
        if "catalog" in phases:
            start = perf_counter()
            catalog(pg, data, args.batch_size)
            timings["catalog"] = perf_counter() - start
            print("Catalog imported.", flush=True)
        ensure_active(pg, data, args.batch_size)
        if "reviews" in phases:
            start = perf_counter()
            ingest_documents(mongo.reviews, data, "reviews", args.batch_size)
            project_ratings(pg, mongo.reviews, data, args.batch_size)
            timings["reviews_and_ratings"] = perf_counter() - start
            print("Reviews imported and ratings projected.", flush=True)
        if "events" in phases:
            start = perf_counter()
            ingest_documents(mongo.activity_events, data, "events", args.batch_size)
            timings["events"] = perf_counter() - start
            print("Activity events imported.", flush=True)
        if "vectors" in phases:
            start = perf_counter()
            project_vectors(pg, data, args.batch_size, args.embedding_batch_size, args.vector_limit)
            timings["vectors"] = perf_counter() - start
            print("POI embeddings projected.", flush=True)
        if "verify" in phases:
            start = perf_counter()
            verify(pg, mongo, data, args.batch_size)
            timings["verify"] = perf_counter() - start
            print("Dataset consistency verified.", flush=True)
    timings["total"] = perf_counter() - started
    return timings


if __name__ == "__main__":
    parser, arguments, dataset = cli()
    try:
        run(arguments, dataset)
    except Exception as error:
        parser.exit(1, f"Ingestion failed: {error}\n")
