import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.stores import StoreUnavailable
from scripts.ingest import configure, mongo_connect, pg_connect, setting
from scripts.reconcile import Audit, audit_ratings
from scripts.refresh_ratings import drain


@unittest.skipUnless(os.getenv("RUN_USER_WORKFLOW_TESTS") == "1", "Requires an initialized isolated stack")
class UserWorkflowTests(unittest.TestCase):
    def setUp(self):
        configure()
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def request(self, method, path, status=200, **kwargs):
        response = self.client.request(method, path, **kwargs)
        self.assertEqual(response.status_code, status, response.text)
        return response.json() if response.content else None

    def new_user(self):
        data = {"display_name": "Workflow test", "email": f"{uuid4().hex}@example.invalid"}
        new = self.request("POST", "/users", 201, json=data)
        return f"/users/{new['id']}", data

    def first(self, path):
        return self.request("GET", path, params={"limit": 1})["items"][0]

    def test_profiles_preferences_and_idempotent_destination_favourites(self):
        profile, data = self.new_user()
        self.request("POST", "/users", 409, json=data)
        listed = self.request("GET", "/users")["items"]
        row = next(item for item in listed if item["id"] == profile.split("/")[-1])
        self.assertNotIn("email", row)
        data["display_name"] = "Updated demo profile"
        self.request("PUT", profile, json=data)
        self.assertEqual(self.request("GET", profile)["display_name"], data["display_name"])

        categories = [row["id"] for row in self.request("GET", "/categories")[:2]]
        prefs = profile + "/preferences"
        self.request("PUT", prefs, json={"category_ids": categories * 2})
        self.request("PUT", prefs, 422, json={"category_ids": [32767]})
        self.assertEqual(self.request("GET", prefs)["category_ids"], sorted(categories))
        self.request("PUT", prefs, json={"category_ids": []})
        self.assertEqual(self.request("GET", prefs)["category_ids"], [])

        destination = self.first("/destinations")["id"]
        favorites = profile + "/favorites/destinations"
        selected = f"{favorites}/{destination}"
        self.request("PUT", f"{favorites}/{uuid4()}", 404)
        self.request("PUT", selected, 204)
        first = self.request("GET", favorites)["items"]
        self.assertEqual([row["id"] for row in first], [destination])
        self.request("PUT", selected, 204)
        self.assertEqual(self.request("GET", favorites)["items"], first)
        self.request("DELETE", selected, 204)
        self.request("DELETE", selected, 204)
        self.assertEqual(self.request("GET", favorites)["items"], [])

    def test_review_crud_both_targets_and_activity_history(self):
        author, _ = self.new_user()
        stranger, _ = self.new_user()
        poi = self.first("/pois")["id"]
        self.request("POST", f"{author}/activity/poi-views", 404, json={"poi_id": str(uuid4())})
        first = self.request("POST", f"{author}/activity/poi-views", 201, json={"poi_id": poi})
        second = self.request("POST", f"{author}/activity/poi-views", 201, json={"poi_id": poi})
        history = self.request("GET", f"{author}/activity", params={"limit": 1})
        self.assertEqual(history["next_offset"], 1)
        self.assertEqual(history["items"][0]["id"], second["id"])
        self.assertEqual(self.request("GET", f"{author}/activity?offset=1")["items"][0]["id"], first["id"])
        self.assertEqual(self.request("GET", f"{stranger}/activity")["items"], [])
        self.request("POST", f"{author}/reviews", 422,
                     json={"target_type": "poi", "target_id": poi, "rating": 6, "comment": "bad rating"})
        for kind, plural in (("poi", "pois"), ("destination", "destinations")):
            with self.subTest(target=kind):
                target = self.first("/" + plural)["id"]
                details = f"/{plural}/{target}"
                before = self.request("GET", details)["item"]["rating_count"]
                payload = {"target_type": kind, "target_id": target, "rating": 3, "comment": "Boa visita.", "language": "pt"}
                created = self.request("POST", f"{author}/reviews", 201, json=payload)
                review_id = created["review"]["id"]
                self.assertEqual(created["rating_refresh"], "updated")
                self.assertEqual(self.request("GET", details)["item"]["rating_count"], before + 1)
                self.assertEqual(self.request("GET", f"{author}/reviews")["items"][0]["id"], review_id)
                change = {"rating": 5, "comment": "Excelente visita."}
                self.request("PUT", f"{stranger}/reviews/{review_id}", 404, json=change)
                self.request("DELETE", f"{stranger}/reviews/{review_id}", 404)
                edited = self.request("PUT", f"{author}/reviews/{review_id}", json=change)
                self.assertEqual(edited["review"]["rating"], 5)
                self.assertIsNone(edited["review"]["language"])
                self.assertEqual(edited["rating_refresh"], "updated")
                self.assertEqual(self.request("DELETE", f"{author}/reviews/{review_id}")["rating_refresh"], "updated")
                self.assertEqual(self.request("GET", details)["item"]["rating_count"], before)
                self.request("DELETE", f"{author}/reviews/{review_id}", 404)

    def test_b06_recovers_after_mongo_write_when_postgres_enqueue_fails(self):
        author, _ = self.new_user()
        target = self.first("/destinations")["id"]
        details = f"/destinations/{target}"
        before = self.request("GET", details)["item"]["rating_count"]
        with patch.object(app.state.interactions, "enqueue_rating", side_effect=StoreUnavailable("postgresql")):
            created = self.request("POST", f"{author}/reviews", 201,
                                   json={"target_type": "destination", "target_id": target,
                                         "rating": 4, "comment": "Teste de reconciliação."})
        self.assertEqual(created["rating_refresh"], "reconciliation_required")
        self.assertEqual(self.request("GET", details)["item"]["rating_count"], before)
        self.assertEqual(self.request("GET", f"{author}/reviews")["items"][0]["id"], created["review"]["id"])

        with pg_connect() as pg, mongo_connect() as client:
            mongo = client[setting("MONGO_APP_DATABASE", "smart_tourism")]
            args = SimpleNamespace(batch_size=100, enqueue_repairs=True)
            audit = Audit(10)
            audit_ratings(pg, mongo, audit, args)
            self.assertEqual(audit.counts["rating_mismatch"], 1)
            self.assertEqual(audit.enqueued["REFRESH_RATING"], 1)
            retry = Audit(10)
            audit_ratings(pg, mongo, retry, args)
            self.assertEqual(retry.enqueued["REFRESH_RATING"], 0)
            self.assertEqual(drain(pg, mongo.reviews, 100), {"selected": 1, "completed": 1})
        self.assertEqual(self.request("GET", details)["item"]["rating_count"], before + 1)

        path = f"{author}/reviews/{created['review']['id']}"
        with patch.object(app.state.interactions, "project_rating", side_effect=StoreUnavailable("mongodb")):
            result = self.request("DELETE", path)
        self.assertEqual(result["rating_refresh"], "pending")
        self.assertEqual(self.request("GET", f"{author}/reviews")["items"], [])
        self.assertEqual(self.request("GET", details)["item"]["rating_count"], before + 1)
        with pg_connect() as pg, mongo_connect() as client:
            self.assertEqual(drain(pg, client[setting("MONGO_APP_DATABASE", "smart_tourism")].reviews, 100),
                             {"selected": 1, "completed": 1})
        self.assertEqual(self.request("GET", details)["item"]["rating_count"], before)
