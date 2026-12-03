import os
import unittest
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from scripts import background_jobs as jobs

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.getenv("JOBS_TEST_DATABASE"), "Requires a fresh disposable PostgreSQL test database")
class BackgroundJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from psycopg import errors, sql

        from scripts.ingest import pg_connect

        cls.errors = errors
        database = os.environ["JOBS_TEST_DATABASE"]
        if not database.startswith("jobs_test_") or len(database) < 15:
            raise RuntimeError("JOBS_TEST_DATABASE must be a fresh jobs_test_… database name.")
        with pg_connect() as admin:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        cls.previous_database = os.getenv("POSTGRES_DB")
        os.environ["POSTGRES_DB"] = database
        cls.addClassCleanup(cls.restore_database)
        cls.pg_connect = staticmethod(pg_connect)
        cls.pg = pg_connect()
        cls.addClassCleanup(cls.pg.close)
        cls.pg.execute("CREATE EXTENSION postgis")
        cls.pg.execute((ROOT / "database/relational/schema.sql").read_text(encoding="utf-8"))
        cls.migration = (ROOT / "database/relational/migrations/001_pending_jobs.sql").read_text(encoding="utf-8")

    @classmethod
    def restore_database(cls):
        if cls.previous_database is None:
            os.environ.pop("POSTGRES_DB", None)
        else:
            os.environ["POSTGRES_DB"] = cls.previous_database

    def rows(self, target):
        return dict(self.pg.execute("SELECT id, status FROM background_jobs WHERE target_id = %s", (target,)))

    def test_append_coalesce_and_complete_only_claimed_job(self):
        target = uuid4()
        with self.pg.transaction(), self.pg.cursor() as cursor:
            jobs.enqueue(cursor, "UPSERT_POI_VECTOR", "poi", [target, target])
            jobs.lock_targets(cursor, "poi", [target])
            claimed = jobs.claim(cursor, "UPSERT_POI_VECTOR", "poi", [target])
        first = claimed[target]

        with self.pg_connect() as producer, producer.cursor() as cursor:
            jobs.enqueue(cursor, "UPSERT_POI_VECTOR", "poi", [target, target])
        rows = self.rows(target)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[first], "processing")
        second, = [job for job, state in rows.items() if state == "pending"]

        with self.pg.transaction(), self.pg.cursor() as cursor:
            jobs.lock_targets(cursor, "poi", [target])
            self.assertEqual(jobs.claim(cursor, "UPSERT_POI_VECTOR", "poi", [target]), {})
            with self.pg_connect() as other_worker:
                available, = other_worker.execute(
                    "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"tourism-job:poi:{target}",),
                ).fetchone()
                self.assertFalse(available)
            jobs.complete(cursor, claimed)
        self.assertEqual(self.rows(target), {first: "completed", second: "pending"})
        with self.pg.transaction(), self.pg.cursor() as cursor:
            jobs.lock_targets(cursor, "poi", [target])
            successor = jobs.claim(cursor, "UPSERT_POI_VECTOR", "poi", [target])
            self.assertEqual(successor, {target: second})
            jobs.complete(cursor, successor)

    def test_rollback_and_delayed_retry_for_user_deletion(self):
        target = uuid4()
        with self.pg.cursor() as cursor:
            jobs.enqueue(cursor, "DELETE_USER", "user", [target])
        first, = self.rows(target)
        with self.assertRaisesRegex(RuntimeError, "simulated failure"):
            with self.pg.transaction(), self.pg.cursor() as cursor:
                jobs.lock_targets(cursor, "user", [target])
                self.assertEqual(jobs.claim(cursor, "DELETE_USER", "user", [target]), {target: first})
                raise RuntimeError("simulated failure")
        self.assertEqual(self.rows(target), {first: "pending"})
        with self.pg.cursor() as cursor:
            with self.assertRaises(ValueError):
                jobs.retry_failed(cursor, first, timedelta())
            cursor.execute("UPDATE background_jobs SET status = 'failed' WHERE id = %s", (first,))
            retry = jobs.retry_failed(cursor, first, timedelta(minutes=5))
            self.assertIsNotNone(retry)
            self.assertIsNone(jobs.retry_failed(cursor, first, timedelta()))
        with self.pg.transaction(), self.pg.cursor() as cursor:
            jobs.lock_targets(cursor, "user", [target])
            self.assertEqual(jobs.claim(cursor, "DELETE_USER", "user", [target]), {})
        self.assertEqual(self.rows(target), {first: "failed", retry: "pending"})
        self.assertEqual(self.pg.execute("SELECT attempts FROM background_jobs WHERE id = %s", (retry,)).fetchone(), (1,))

    def test_migration_rejects_duplicates_without_losing_rows(self):
        target = uuid4()
        self.pg.execute("DROP INDEX background_jobs_pending_uniq")
        self.pg.execute(
            """INSERT INTO background_jobs(job_type, target_type, target_id)
               VALUES ('REFRESH_RATING', 'poi', %s), ('REFRESH_RATING', 'poi', %s)""", (target, target),
        )
        before = self.rows(target)
        with self.assertRaisesRegex(self.errors.RaiseException, "duplicate target/type groups"):
            self.pg.execute(self.migration)
        self.pg.execute("ROLLBACK")
        self.assertEqual(self.rows(target), before)
        self.assertIsNone(self.pg.execute("SELECT to_regclass('background_jobs_pending_uniq')").fetchone()[0])
        # Simulate the operator's explicit resolution while preserving the original row.
        self.pg.execute("UPDATE background_jobs SET status = 'failed' WHERE id = %s", (next(iter(before)),))
        after = self.rows(target)
        self.pg.execute(self.migration)
        self.pg.execute(self.migration)
        self.assertEqual(self.rows(target), after)
        with self.pg.cursor() as cursor:
            jobs.enqueue(cursor, "REFRESH_RATING", "poi", [target])
        self.assertEqual(self.rows(target), after)
