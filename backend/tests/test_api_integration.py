import os
import unittest
from datetime import UTC, date, datetime, time

from fastapi.testclient import TestClient

from backend.app.main import app
from scripts.ingest import configure, mongo_connect
from scripts.tourism_data import ENTITIES, PROFILES, Dataset


@unittest.skipUnless(os.getenv("RUN_API_INTEGRATION") == "1", "Requires initialized Docker services with small E5 data")
class ApiIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure()
        seed = int(os.getenv("API_TEST_SEED", "2026"))
        anchor = datetime.combine(date.fromisoformat(os.getenv("API_TEST_AS_OF", "2026-12-03")), time.min, tzinfo=UTC)
        cls.data = Dataset("small", seed, anchor, dict(zip(ENTITIES, PROFILES["small"], strict=True)))
        cls.client = TestClient(app)
        cls.client.__enter__()
        cls.addClassCleanup(cls.client.__exit__, None, None, None)

    def get(self, url, **kwargs):
        response = self.client.get(url, **kwargs)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_w01_w02_w03_catalog_reviews_and_radius(self):
        destination = str(self.data.ids["destinations"][0])
        poi = str(self.data.ids["pois"][0])
        catalogue = self.get("/pois", params={"destination_id": destination, "limit": 2})
        self.assertEqual(len(catalogue["items"]), 2)
        self.assertEqual(catalogue["next_offset"], 2)
        self.assertTrue(all(row["destination_id"] == destination for row in catalogue["items"]))
        with mongo_connect() as mongo:
            db = mongo[os.getenv("MONGO_APP_DATABASE", "smart_tourism")]
            for kind, plural, identifier in (("poi", "pois", poi), ("destination", "destinations", destination)):
                details = self.get(f"/{plural}/{identifier}")
                self.assertEqual(details["reviews_status"], "available")
                self.assertEqual(details["item"]["id"], identifier)
                expected = db.reviews.find({"target_type": kind, "target_id": identifier}).sort(
                    [("created_at", -1), ("_id", -1)],
                ).limit(5)
                self.assertEqual([row["id"] for row in details["recent_reviews"]],
                                 [str(row["_id"]) for row in expected])
        lon, lat = self.data.destination_centers[0]
        result = self.get("/search/nearby", params={"lat": lat, "lon": lon, "radius_m": 15000,
                                                   "destination_id": destination, "limit": 30})
        self.assertIn(poi, [row["id"] for row in result["items"]])
        self.assertTrue(all(0 <= row["distance_m"] <= 15000 for row in result["items"]))

    def test_w04_w05_real_vectors_and_canonical_results(self):
        categories = self.get("/categories")
        museum = next(row["id"] for row in categories if row["slug"] == "museum")
        response = self.get("/search/semantic", params={
            "q": "Museus tranquilos no Porto", "category_id": museum, "lat": 41.15, "lon": -8.61,
            "radius_m": 20000, "limit": 4,
        })
        self.assertTrue(response)
        self.assertTrue(all(row["category_id"] == museum for row in response))
        self.assertEqual([row["score"] for row in response], sorted([row["score"] for row in response], reverse=True))
        user = self.data.ids["users"][0]
        favorites = {str(poi) for author, poi, _ in self.data.favorites() if author == user}
        result = self.get(f"/users/{user}/recommendations", params={"limit": 5})
        self.assertEqual(result["strategy"], "personalized")
        self.assertEqual(result["degraded_sources"], [])
        self.assertTrue(result["items"])
        self.assertFalse(favorites & {row["id"] for row in result["items"]})
