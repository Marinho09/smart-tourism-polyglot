"""Drain pending rating refresh jobs, including repairs enqueued by B06."""

import argparse
import json

from scripts import background_jobs as jobs
from scripts.ingest import RATING_JOB, TARGET_TABLES, configure, mongo_connect, pg_connect, rating_batch, setting


def refresh_rating(pg, reviews, target_type, target_id):
    table, _ = TARGET_TABLES[target_type]
    with pg.transaction(), pg.cursor() as cursor:
        jobs.lock_targets(cursor, target_type, [target_id])
        claimed = jobs.claim(cursor, RATING_JOB, target_type, [target_id])
        if not claimed:
            return False
        rows = rating_batch(pg, reviews, target_type, table, [target_id])
        for identifier, _, (count, average), _ in rows:
            cursor.execute(
                f"UPDATE {table} SET rating_count = %s, rating_average = %s, ratings_updated_at = now() WHERE id = %s",
                (count, average, identifier),
            )
        jobs.complete(cursor, claimed)
    return True


def drain(pg, reviews, limit):
    pending = pg.execute(
        """SELECT target_type, target_id FROM background_jobs
           WHERE job_type = %s AND status = 'pending' AND available_at <= now()
           ORDER BY available_at, created_at, id LIMIT %s""",
        (RATING_JOB, limit),
    ).fetchall()
    completed = sum(refresh_rating(pg, reviews, kind, identifier) for kind, identifier in pending)
    return {"selected": len(pending), "completed": completed}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000.")
    try:
        configure()
        with pg_connect() as pg, mongo_connect() as client:
            mongo = client[setting("MONGO_APP_DATABASE", "smart_tourism")]
            print(json.dumps(drain(pg, mongo.reviews, args.limit)))
    except Exception as error:
        parser.exit(1, f"Rating refresh failed: {error}\n")
