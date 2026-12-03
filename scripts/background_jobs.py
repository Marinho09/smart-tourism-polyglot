"""Pending-job deduplication and transactional claims for the offline loader."""

from datetime import timedelta


ENQUEUE = """INSERT INTO background_jobs(job_type, target_type, target_id, attempts, available_at)
             VALUES (%s, %s, %s, %s, now() + %s)
             ON CONFLICT (job_type, target_type, target_id) WHERE status = 'pending' DO NOTHING"""


def enqueue(cursor, kind, target_type, ids):
    cursor.executemany(ENQUEUE, [(kind, target_type, target, 0, timedelta()) for target in ids])
    return cursor.rowcount


def lock_targets(cursor, target_type, ids):
    # Share this key with future workers, including different job types for the same target.
    cursor.executemany(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        [(f"tourism-job:{target_type}:{target}",) for target in sorted(set(ids))],
    )


def claim(cursor, kind, target_type, ids):
    """Call under the target locks and keep the transaction open through completion."""
    cursor.execute(
        """UPDATE background_jobs AS pending
           SET status = 'processing', locked_at = now(), updated_at = now()
           WHERE pending.job_type = %s AND pending.target_type = %s AND pending.target_id = ANY(%s)
             AND pending.status = 'pending' AND pending.available_at <= now()
             AND NOT EXISTS (
                 SELECT 1 FROM background_jobs AS active
                 WHERE active.target_type = pending.target_type AND active.target_id = pending.target_id
                   AND active.status = 'processing'
             )
           RETURNING pending.id, pending.target_id""",
        (kind, target_type, list(ids)),
    )
    return {target: job for job, target in cursor}


def complete(cursor, claimed):
    cursor.execute(
        """UPDATE background_jobs SET status = 'completed', locked_at = NULL, last_error = NULL, updated_at = now()
           WHERE id = ANY(%s) AND status = 'processing'""",
        (list(claimed.values()),),
    )
    if cursor.rowcount != len(claimed):
        raise RuntimeError("A claimed job changed before its acknowledgment.")


def targets(cursor, kind, target_type, ids, status):
    rows = cursor.execute(
        """SELECT DISTINCT target_id FROM background_jobs
           WHERE job_type = %s AND target_type = %s AND target_id = ANY(%s) AND status = %s""",
        (kind, target_type, list(ids), status),
    )
    return {row[0] for row in rows}


def retry_failed(cursor, job_id, delay):
    """Schedule a failed job's next attempt without updating its history."""
    if delay < timedelta():
        raise ValueError("Retry delay must be nonnegative.")
    row = cursor.execute(
        """SELECT job_type, target_type, target_id, attempts
           FROM background_jobs WHERE id = %s AND status = 'failed'""",
        (job_id,),
    ).fetchone()
    if row is None:
        raise ValueError("Only failed jobs can be retried.")
    kind, target_type, target, attempts = row
    cursor.execute(ENQUEUE + " RETURNING id", (kind, target_type, target, attempts + 1, delay))
    inserted = cursor.fetchone()
    return inserted[0] if inserted else None
