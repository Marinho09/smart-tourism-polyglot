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
from uuid import uuid5

import psycopg
from bson import ObjectId
from dotenv import load_dotenv
from pymongo import MongoClient, UpdateOne

from database.vector import init as qdrant
from scripts.tourism_data import CATEGORIES, ENTITIES, PROFILES, Dataset

MODEL = "intfloat/multilingual-e5-small"
MODEL_REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
TEMPLATE = "v1"
PHASES = ("catalog", "reviews", "events", "vectors", "verify")
TARGET_TABLES = {"destination": ("destinations", "destinations"), "poi": ("points_of_interest", "pois")}
VECTOR_JOB = "UPSERT_POI_VECTOR"
RATING_JOB = "REFRESH_RATING"
POINT = "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography"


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
            (f"""INSERT INTO points_of_interest(id, destination_id, category_id, name, description, location, created_at, updated_at)
                 SELECT id, destination, category, name, description, location, stamp, stamp
                 FROM (VALUES (%s::uuid, %s::uuid, %s::smallint, %s, %s, {POINT}, %s::timestamptz))
                 AS input(id, destination, category, name, description, location, stamp)
                 ON CONFLICT (id) DO NOTHING""", data.pois(category_ids)),
            ("""INSERT INTO user_preferences(user_id, category_id, created_at)
                VALUES (%s, %s, %s) ON CONFLICT (user_id, category_id) DO NOTHING""",
             data.preferences(category_ids)),
            ("""INSERT INTO favorites(user_id, poi_id, created_at)
                VALUES (%s, %s, %s) ON CONFLICT (user_id, poi_id) DO NOTHING""", data.favorites()),
        )
        for statement, rows in imports:
            for batch in batched(rows, batch_size):
                cursor.executemany(statement, batch)
        for ids in batched(data.ids["pois"], batch_size):
            enqueue(cursor, data, VECTOR_JOB, "poi", ids)


def categories(pg):
    rows = dict(pg.execute("SELECT slug, id FROM categories WHERE slug = ANY(%s)",
                           ([category[0] for category in CATEGORIES],)).fetchall())
    return {slug: rows[slug] for slug, *_ in CATEGORIES}


def enqueue(cursor, data, kind, target_type, ids, *, reopen=False):
    conflict = """DO UPDATE SET status = 'pending', locked_at = NULL, updated_at = now()
                  WHERE background_jobs.status <> 'pending'""" if reopen else "DO NOTHING"
    cursor.executemany(
        f"""INSERT INTO background_jobs(id, job_type, target_type, target_id)
            VALUES (%s, %s, %s, %s) ON CONFLICT (id) {conflict}""",
        [(job_id(data, kind, target_type, target), kind, target_type, target) for target in ids],
    )


def job_id(data, kind, target_type, target):
    return uuid5(data.namespace, f"{kind}:{target_type}:{target}")


def complete(cursor, data, kind, target_type, ids):
    cursor.execute(
        """UPDATE background_jobs SET status = 'completed', locked_at = NULL, last_error = NULL, updated_at = now()
           WHERE id = ANY(%s) AND status <> 'completed'""",
        ([job_id(data, kind, target_type, target) for target in ids],),
    )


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


def rating_rows(pg, reviews, data, batch_size):
    for target_type, (table, entity) in TARGET_TABLES.items():
        for ids in batched(data.ids[entity], batch_size):
            aggregates = {
                row["_id"]: (row["count"], (Decimal(row["total"]) / row["count"]).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP))
                for row in reviews.aggregate([
                    {"$match": {"target_type": target_type, "target_id": {"$in": list(map(str, ids))}}},
                    {"$group": {"_id": "$target_id", "count": {"$sum": 1}, "total": {"$sum": "$rating"}}},
                ])
            }
            rows = pg.execute(
                f"SELECT id, rating_count, rating_average, ratings_updated_at FROM {table} WHERE id = ANY(%s)",
                (list(ids),),
            ).fetchall()
            yield target_type, table, [
                (identifier, (count, average), aggregates.get(str(identifier), (0, None)), updated)
                for identifier, count, average, updated in rows
            ]


def project_ratings(pg, reviews, data, batch_size):
    for target_type, table, rows in rating_rows(pg, reviews, data, batch_size):
        complete_ids = completed_jobs(pg, data, RATING_JOB, target_type, [row[0] for row in rows])
        changes = [(count, average, identifier) for identifier, current, (count, average), updated in rows
                   if current != (count, average) or updated is None]
        ids = {row[2] for row in changes} | {row[0] for row in rows if row[0] not in complete_ids}
        if not ids:
            continue
        with pg.transaction(), pg.cursor() as cursor:
            enqueue(cursor, data, RATING_JOB, target_type, ids, reopen=True)
            cursor.executemany(
                f"""UPDATE {table} SET rating_count = %s, rating_average = %s, ratings_updated_at = now()
                    WHERE id = %s""", changes,
            )
            complete(cursor, data, RATING_JOB, target_type, ids)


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
            "model_version": f"multilingual-e5-small@{MODEL_REVISION}", "text_template_version": TEMPLATE,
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


def project_vectors(pg, data, batch_size, embedding_batch_size):
    model = None
    for ids in batched(data.ids["pois"], batch_size):
        inputs = vector_inputs(pg, ids)
        existing = retrieve_vectors(ids)
        changes = [(identifier, text, payload) for identifier, text, payload in inputs
                   if needs_vector(existing.get(str(identifier)), payload)]
        if changes:
            with pg.transaction(), pg.cursor() as cursor:
                enqueue(cursor, data, VECTOR_JOB, "poi", [row[0] for row in changes], reopen=True)
            if model is None:
                from sentence_transformers import SentenceTransformer

                model = SentenceTransformer(MODEL, revision=MODEL_REVISION, device="cpu",
                                            model_kwargs={"use_safetensors": True})
                model.max_seq_length = 512
            for batch in batched(changes, embedding_batch_size):
                vectors = model.encode([row[1] for row in batch], batch_size=embedding_batch_size,
                                       normalize_embeddings=True, show_progress_bar=False).tolist()
                points = []
                for (identifier, _, payload), vector in zip(batch, vectors, strict=True):
                    if not valid_vector(vector):
                        raise RuntimeError(f"E5 produced an invalid vector for {identifier}")
                    points.append({"id": str(identifier), "vector": vector, "payload": payload})
                result = qdrant.request("PUT", qdrant.COLLECTION + "/points?wait=true", {"points": points})
                if result["status"] != "completed":
                    raise RuntimeError(f"Qdrant upsert did not complete: {result['status']}")
                with pg.transaction(), pg.cursor() as cursor:
                    complete(cursor, data, VECTOR_JOB, "poi", [row[0] for row in batch])
        unfinished = set(ids) - completed_jobs(pg, data, VECTOR_JOB, "poi", ids)
        if unfinished:
            with pg.transaction(), pg.cursor() as cursor:
                enqueue(cursor, data, VECTOR_JOB, "poi", unfinished)
                complete(cursor, data, VECTOR_JOB, "poi", unfinished)


def verify_documents(collection, data, entity, batch_size):
    for batch in batched(documents(data, entity), batch_size):
        expected = {doc["_id"]: doc for doc in batch}
        actual = {doc["_id"]: doc for doc in collection.find({"_id": {"$in": list(expected)}})}
        if actual != expected:
            bad = next(identifier for identifier, doc in expected.items() if actual.get(identifier) != doc)
            raise RuntimeError(f"Missing or inconsistent {entity} document {bad}")
    prefix = data.document_prefix(entity)
    count = collection.count_documents({"_id": {
        "$gte": ObjectId(prefix + bytes(4)), "$lte": ObjectId(prefix + b"\xff" * 4),
    }})
    if count != data.sizes[entity]:
        raise RuntimeError(f"Unexpected {entity} count: {count}")


def completed_jobs(pg, data, kind, target_type, ids):
    jobs = [job_id(data, kind, target_type, identifier) for identifier in ids]
    return {row[0] for row in pg.execute(
        "SELECT target_id FROM background_jobs WHERE id = ANY(%s) AND status = 'completed'", (jobs,),
    )}


def verify(pg, mongo, data, batch_size):
    category_ids = categories(pg)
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
    for entity, collection in (("reviews", mongo.reviews), ("events", mongo.activity_events)):
        verify_documents(collection, data, entity, batch_size)
    for _, table, rows in rating_rows(pg, mongo.reviews, data, batch_size):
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
            if completed_jobs(pg, data, kind, target_type, ids) != set(ids):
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
    parser.add_argument("--phase", choices=(*PHASES, "all"), default="all")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date(2026, 12, 3))
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--embedding-batch-size", type=int, default=16)
    for entity in ENTITIES:
        parser.add_argument("--" + entity, type=int)
    args = parser.parse_args()
    sizes = {entity: getattr(args, entity) if getattr(args, entity) is not None else default
             for entity, default in zip(ENTITIES, PROFILES[args.profile], strict=True)}
    if any(sizes[entity] < 1 for entity in ("destinations", "pois", "users")):
        parser.error("destinations, pois and users must be positive")
    if any(not 0 <= sizes[entity] <= 2**32 for entity in ("reviews", "events")):
        parser.error("reviews and events must be between 0 and 2^32")
    if not 1 <= args.batch_size <= 1000 or not 1 <= args.embedding_batch_size <= 128:
        parser.error("batch size must be 1–1,000 and embedding batch size 1–128")
    anchor = datetime.combine(args.as_of, time.min, tzinfo=UTC)
    age = (datetime.now(UTC) - anchor).days
    if not 0 <= age < 305:
        parser.error("--as-of must be a UTC date in the past 305 days so events stay within TTL")
    return parser, args, Dataset(args.profile, args.seed, anchor, sizes)


def run(args, data):
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", interpolate=False)
    os.environ["QDRANT_URL"] = setting("QDRANT_URL", f"http://127.0.0.1:{setting('QDRANT_HTTP_PORT', '6333')}")
    phases = PHASES if args.phase == "all" else (args.phase,)
    print(f"Dataset {data.profile} / seed {data.seed} / {data.anchor.date()} / {data.namespace}", flush=True)
    with ExitStack() as stack:
        pg = stack.enter_context(pg_connect())
        locked, = pg.execute("SELECT pg_try_advisory_lock(384202603)").fetchone()
        if not locked:
            raise RuntimeError("Another tourism ingestion or verification is running.")
        if set(phases) & {"reviews", "events", "verify"}:
            client = stack.enter_context(mongo_connect())
            mongo = client[setting("MONGO_APP_DATABASE", "smart_tourism")]
            if not {"reviews", "activity_events"}.issubset(mongo.list_collection_names()):
                raise RuntimeError("Initialize MongoDB and Qdrant with scripts/storage.ps1 first.")
        if "vectors" in phases or "verify" in phases:
            qdrant.verify_schema()
        if "catalog" in phases:
            catalog(pg, data, args.batch_size)
            print("Catalog imported.", flush=True)
        ensure_active(pg, data, args.batch_size)
        if "reviews" in phases:
            ingest_documents(mongo.reviews, data, "reviews", args.batch_size)
            project_ratings(pg, mongo.reviews, data, args.batch_size)
            print("Reviews imported and ratings projected.", flush=True)
        if "events" in phases:
            ingest_documents(mongo.activity_events, data, "events", args.batch_size)
            print("Activity events imported.", flush=True)
        if "vectors" in phases:
            project_vectors(pg, data, args.batch_size, args.embedding_batch_size)
            print("POI embeddings projected.", flush=True)
        if "verify" in phases:
            verify(pg, mongo, data, args.batch_size)
            print("Dataset consistency verified.", flush=True)


if __name__ == "__main__":
    parser, arguments, dataset = cli()
    try:
        run(arguments, dataset)
    except Exception as error:
        parser.exit(1, f"Ingestion failed: {error}\n")
