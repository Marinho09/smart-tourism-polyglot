"""Audit B06 across the three stores and optionally enqueue non-deletion repairs."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import timedelta
from itertools import batched
from uuid import UUID

from database.vector import init as qdrant
from scripts import background_jobs as jobs
from scripts.ingest import (
    RATING_JOB, TARGET_TABLES, VECTOR_JOB, configure, mongo_connect, needs_vector, pg_connect,
    rating_batch, retrieve_vectors, setting, vector_inputs,
)

ACTIVE_POI = "p.deleted_at IS NULL AND d.deleted_at IS NULL"


class Audit:
    def __init__(self, examples):
        self.limit = examples
        self.counts = Counter()
        self.examples = defaultdict(list)
        self.enqueued = Counter()

    def add(self, issue, reference, occurrences=1):
        self.counts[issue] += occurrences
        if len(self.examples[issue]) < self.limit:
            self.examples[issue].append(str(reference))


def pages(pg, query, size):
    last = None
    while True:
        rows = pg.execute(query, (last, last, size)).fetchall()
        if not rows:
            return
        yield [row[0] for row in rows]
        last = rows[-1][0]


def enqueue(pg, job_type, target_type, ids):
    if ids:
        with pg.transaction(), pg.cursor() as cursor:
            return jobs.enqueue(cursor, job_type, target_type, ids)
    return 0


def audit_vectors(pg, audit, args):
    query = f"""SELECT p.id FROM points_of_interest p JOIN destinations d ON d.id = p.destination_id
                WHERE {ACTIVE_POI} AND (%s::uuid IS NULL OR p.id > %s::uuid)
                ORDER BY p.id LIMIT %s"""
    for ids in pages(pg, query, args.batch_size):
        existing = retrieve_vectors(ids)
        repairs = []
        for identifier, _, payload in vector_inputs(pg, ids):
            point = existing.get(str(identifier))
            if needs_vector(point, payload):
                audit.add("missing_vector" if point is None else "stale_vector", identifier)
                repairs.append(identifier)
        if args.enqueue_repairs:
            audit.enqueued[VECTOR_JOB] += enqueue(pg, VECTOR_JOB, "poi", repairs)

    offset = None
    while True:
        body = {"limit": args.batch_size, "with_payload": False, "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        page = qdrant.request("POST", qdrant.COLLECTION + "/points/scroll", body)
        ids = set()
        for point in page["points"]:
            value = point["id"]
            if not isinstance(value, str):
                audit.add("orphan_vector", value)
                continue
            try:
                ids.add(UUID(value))
            except ValueError:
                audit.add("orphan_vector", value)
        active = {row[0] for row in pg.execute(
            f"""SELECT p.id FROM points_of_interest p JOIN destinations d ON d.id = p.destination_id
                WHERE {ACTIVE_POI} AND p.id = ANY(%s)""", (list(ids),)
        )}
        for identifier in sorted(ids - active):
            audit.add("orphan_vector", identifier)
        offset = page["next_page_offset"]
        if offset is None:
            break


def audit_ratings(pg, mongo, audit, args):
    for target_type, (table, _) in TARGET_TABLES.items():
        query = f"SELECT id FROM {table} WHERE (%s::uuid IS NULL OR id > %s::uuid) ORDER BY id LIMIT %s"
        for ids in pages(pg, query, args.batch_size):
            repairs = []
            for identifier, stored, expected, _ in rating_batch(pg, mongo.reviews, target_type, table, ids):
                if stored != expected:
                    audit.add("rating_mismatch", f"{target_type}/{identifier}")
                    repairs.append(identifier)
            if args.enqueue_repairs:
                audit.enqueued[RATING_JOB] += enqueue(pg, RATING_JOB, target_type, repairs)


def audit_authors(pg, mongo, audit, args):
    for collection in (mongo.reviews, mongo.activity_events):
        groups = collection.aggregate([
            {"$match": {"user_id": {"$type": "string"}}},
            {"$group": {"_id": "$user_id", "count": {"$sum": 1}}},
        ], allowDiskUse=True)
        for group in batched(groups, args.batch_size):
            authors = Counter()
            for row in group:
                try:
                    authors[UUID(row["_id"])] += row["count"]
                except ValueError:
                    audit.add(f"{collection.name}_invalid_author", "non-UUID", row["count"])
            states = dict(pg.execute("SELECT id, status FROM users WHERE id = ANY(%s)", (list(authors),)))
            for author, count in authors.items():
                state = states.get(author)
                if state != "active":
                    label = "missing_author" if state is None else "deletion_pending_author"
                    audit.add(f"{collection.name}_{label}", author, count)
    rows = pg.execute(
        """SELECT u.id FROM users u WHERE u.status = 'deletion_pending'
           AND NOT EXISTS (
               SELECT 1 FROM background_jobs j WHERE j.target_type = 'user' AND j.target_id = u.id
                   AND j.job_type = 'DELETE_USER' AND j.status IN ('pending', 'processing')
           ) ORDER BY u.id"""
    )
    for identifier, in rows:
        audit.add("deletion_pending_without_active_job", identifier)


def job_health(pg, stale_minutes, ratings_only=False):
    scope = " AND job_type = 'REFRESH_RATING'" if ratings_only else ""
    return {
        "status_counts": dict(pg.execute(f"SELECT status, count(*) FROM background_jobs WHERE TRUE {scope} GROUP BY status")),
        "oldest_unfinished_seconds": pg.execute(
            f"""SELECT EXTRACT(epoch FROM now() - min(created_at))
                FROM background_jobs WHERE status IN ('pending', 'processing', 'failed') {scope}"""
        ).fetchone()[0],
        "stale_processing": pg.execute(
            f"""SELECT count(*) FROM background_jobs
                WHERE status = 'processing' AND (locked_at IS NULL OR locked_at < now() - %s) {scope}""",
            (timedelta(minutes=stale_minutes),)
        ).fetchone()[0],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=250)
    parser.add_argument("--examples", type=int, default=10)
    parser.add_argument("--stale-minutes", type=int, default=15)
    parser.add_argument("--enqueue-repairs", action="store_true", help="Enqueue rating refreshes and vector upserts")
    parser.add_argument("--ratings-only", action="store_true", help="Audit PostgreSQL/MongoDB ratings without Qdrant")
    parser.add_argument("--fail-on-drift", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 1000 or args.examples < 0 or args.stale_minutes <= 0:
        parser.error("Use batch size 1–1,000, nonnegative examples and a positive stale threshold.")
    try:
        configure()
        audit = Audit(args.examples)
        with pg_connect() as pg, mongo_connect() as client:
            if not args.enqueue_repairs:
                pg.execute("SET default_transaction_read_only = on")
            elif pg.execute("SELECT to_regclass('public.background_jobs_pending_uniq')").fetchone()[0] is None:
                raise RuntimeError("Apply PostgreSQL migration 001_pending_jobs.sql before enqueueing repairs.")
            mongo = client[setting("MONGO_APP_DATABASE", "smart_tourism")]
            required = {"reviews"} if args.ratings_only else {"reviews", "activity_events"}
            if not required.issubset(mongo.list_collection_names()):
                raise RuntimeError("Initialize MongoDB first.")
            if not args.ratings_only:
                qdrant.verify_schema()
                audit_vectors(pg, audit, args)
            audit_ratings(pg, mongo, audit, args)
            if not args.ratings_only:
                audit_authors(pg, mongo, audit, args)
            health = job_health(pg, args.stale_minutes, args.ratings_only)
        report = {"mode": "enqueue_repairs" if args.enqueue_repairs else "read_only",
                  "scope": "ratings" if args.ratings_only else "all",
                  "issues": dict(audit.counts), "examples": dict(audit.examples),
                  "jobs_enqueued": dict(audit.enqueued), "jobs": health}
        print(json.dumps(report, indent=2, default=float))
        if args.fail_on_drift and (audit.counts or health["stale_processing"] or health["status_counts"].get("failed")):
            parser.exit(2)
    except Exception as error:
        parser.exit(1, f"Reconciliation failed: {error}\n")
