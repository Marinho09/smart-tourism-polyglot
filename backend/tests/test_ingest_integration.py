import os
import subprocess
import sys
import unittest
from datetime import UTC, datetime, time

from scripts.tourism_data import ENTITIES, PROFILES, Dataset


@unittest.skipUnless(os.getenv("RUN_INGEST_INTEGRATION") == "1", "Requires an initialized isolated Compose stack")
class IngestIntegrationTests(unittest.TestCase):
    def test_small_replay_preserves_database_and_job_counts(self):
        from database.vector import init as qdrant
        from scripts.ingest import mongo_connect, pg_connect, retrieve_vectors, setting, valid_vector

        seed = 3101
        sizes = dict(zip(ENTITIES, PROFILES["small"], strict=True))
        anchor = datetime.combine(datetime.now(UTC).date(), time.min, tzinfo=UTC)
        data = Dataset("small", seed, anchor, sizes)
        command = [sys.executable, "-m", "scripts.ingest", "--profile", "small", "--seed", str(seed),
                   "--as-of", data.anchor.date().isoformat()]
        os.environ.setdefault("QDRANT_URL", f"http://127.0.0.1:{setting('QDRANT_HTTP_PORT', '6333')}")

        def counts():
            with pg_connect() as pg, mongo_connect() as mongo:
                tables = ("destinations", "points_of_interest", "users", "favorites", "user_preferences",
                          "background_jobs")
                relational = tuple(pg.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in tables)
                db = mongo[setting("MONGO_APP_DATABASE", "smart_tourism")]
                documents = (db.reviews.count_documents({}), db.activity_events.count_documents({}))
                vectors = qdrant.request("POST", qdrant.COLLECTION + "/points/count", {"exact": True})
                return (*relational, *documents, vectors["count"])

        subprocess.run(command, check=True)
        first = counts()
        subprocess.run([*command, "--batch-size", "30"], check=True)
        self.assertEqual(counts(), first)
        points = retrieve_vectors(data.ids["pois"])
        self.assertEqual(set(points), set(map(str, data.ids["pois"])))
        self.assertTrue(all(valid_vector(point["vector"]) for point in points.values()))
