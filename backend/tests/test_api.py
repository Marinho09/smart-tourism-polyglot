import unittest
from unittest.mock import AsyncMock, Mock
from uuid import UUID

from fastapi.testclient import TestClient

from backend.app.main import Services, create_app
from backend.app.stores import StoreUnavailable

USER = UUID(int=1)
DESTINATION = UUID(int=2)
FAVORITE = UUID(int=3)
VIEWED = UUID(int=4)
OTHER = UUID(int=5)
STALE = UUID(int=6)
EX, EY = [1.0, 0.0] + [0.0] * 382, [0.0, 1.0] + [0.0] * 382


def poi(identifier, **extra):
    return {"id": identifier, "destination_id": DESTINATION, "category_id": 1, "name": "Museu",
            "description": None, "lat": 41.15, "lon": -8.61, "rating_count": 0, "rating_average": None,
            "ratings_updated_at": None, **extra}


def hit(identifier, score):
    return {"id": str(identifier), "score": score}


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.catalog = AsyncMock()
        self.documents = AsyncMock()
        self.vectors = AsyncMock()
        self.encoder = Mock(return_value=EX)
        self.client = TestClient(create_app(Services(self.catalog, self.documents, self.vectors, self.encoder)))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_w01_pagination_and_filters(self):
        self.catalog.list_pois.return_value = [poi(VIEWED), poi(OTHER)]
        result = self.client.get("/pois", params={"limit": 1, "offset": 4, "destination_id": str(DESTINATION),
                                                  "category_id": 1})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["next_offset"], 5)
        self.assertEqual([row["id"] for row in result.json()["items"]], [str(VIEWED)])
        self.catalog.list_pois.assert_awaited_once_with(2, 4, 1, DESTINATION)
        self.assertEqual(self.client.get("/pois?limit=0").status_code, 422)

    def test_w02_details_hide_deleted_targets_and_distinguish_mongo_outage(self):
        self.catalog.detail.return_value = None
        self.assertEqual(self.client.get(f"/pois/{STALE}").status_code, 404)
        self.documents.reviews.assert_not_awaited()
        self.catalog.detail.return_value = poi(VIEWED)
        self.documents.reviews.return_value = []
        result = self.client.get(f"/pois/{VIEWED}").json()
        self.assertEqual((result["reviews_status"], result["recent_reviews"]), ("available", []))
        self.documents.reviews.side_effect = StoreUnavailable("mongodb")
        result = self.client.get(f"/pois/{VIEWED}")
        self.assertEqual(result.status_code, 200)
        self.assertEqual((result.json()["reviews_status"], result.json()["recent_reviews"]), ("unavailable", None))

    def test_w03_radius_validation_and_distance(self):
        self.catalog.list_pois.return_value = [poi(VIEWED, distance_m=45.2)]
        result = self.client.get("/search/nearby?lat=41.15&lon=-8.61&radius_m=2000")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["items"][0]["distance_m"], 45.2)
        self.catalog.list_pois.assert_awaited_once_with(21, 0, None, None, (41.15, -8.61, 2000.0))
        self.assertEqual(self.client.get("/search/nearby?lat=100&lon=0&radius_m=25").status_code, 422)
        self.assertEqual(self.client.get("/search/nearby?lat=0&lon=0").status_code, 422)

    def test_w04_one_batch_keeps_rank_and_revalidates_filters(self):
        self.vectors.search.return_value = [hit(STALE, .99), hit(OTHER, .9), hit(VIEWED, .8), hit(OTHER, .7)]
        self.catalog.hydrate.return_value = {VIEWED: poi(VIEWED), OTHER: poi(OTHER)}
        parameters = {"q": "  museus no Porto  ", "lat": 41.15, "lon": -8.61, "radius_m": 2000,
                      "category_id": 1, "destination_id": str(DESTINATION), "limit": 2}
        result = self.client.get("/search/semantic", params=parameters)
        self.assertEqual(result.status_code, 200)
        self.encoder.assert_called_once_with("museus no Porto")
        self.assertEqual([(row["id"], row["score"]) for row in result.json()], [(str(OTHER), .9), (str(VIEWED), .8)])
        self.catalog.hydrate.assert_awaited_once_with([STALE, OTHER, VIEWED], 1, DESTINATION, (41.15, -8.61, 2000.0))
        self.assertEqual(self.client.get("/search/semantic?q=museums&lat=41").status_code, 422)
        self.assertEqual(self.client.get("/search/semantic?q=%20%20").status_code, 422)
        self.vectors.search.side_effect = StoreUnavailable("qdrant")
        self.assertEqual(self.client.get("/search/semantic?q=museums").status_code, 503)

    def test_w05_weighted_personalization_and_favorites_exclusion(self):
        self.catalog.user_context.return_value = {"categories": [1], "favorites": [FAVORITE]}
        self.documents.recent_views.return_value = [str(VIEWED), str(VIEWED), str(STALE)]
        self.catalog.hydrate.side_effect = [{FAVORITE: poi(FAVORITE), VIEWED: poi(VIEWED)}, {OTHER: poi(OTHER)}]
        self.vectors.retrieve.return_value = [{"id": str(FAVORITE), "vector": EX}, {"id": str(VIEWED), "vector": EY}]
        self.vectors.search.return_value = [hit(FAVORITE, 1), hit(OTHER, .8)]
        response = self.client.get(f"/users/{USER}/recommendations")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["strategy"], "personalized")
        self.assertEqual([row["id"] for row in response.json()["items"]], [str(OTHER)])
        vector = self.vectors.search.call_args.args[0]
        self.assertAlmostEqual(vector[0], 3 / (10 ** .5))
        self.assertAlmostEqual(vector[1], 1 / (10 ** .5))
        self.assertEqual(self.vectors.search.call_args.kwargs["excluded"], {FAVORITE})
        self.assertEqual(set(self.vectors.retrieve.call_args.args[0]), {FAVORITE, VIEWED})

    def test_w05_fallback_and_user_visibility(self):
        self.documents.recent_views.return_value = []
        self.catalog.user_context.return_value = None
        self.assertEqual(self.client.get(f"/users/{USER}/recommendations").status_code, 404)
        self.catalog.hydrate.return_value = {}
        self.catalog.popular.return_value = [poi(OTHER)]
        self.catalog.user_context.return_value = {"categories": [], "favorites": []}
        response = self.client.get(f"/users/{USER}/recommendations").json()
        self.assertEqual((response["strategy"], response["items"][0]["score"]), ("popular", None))
        self.vectors.retrieve.assert_not_awaited()
        self.catalog.user_context.return_value = {"categories": [1], "favorites": [FAVORITE]}
        self.documents.recent_views.side_effect = StoreUnavailable("mongodb")
        self.catalog.hydrate.return_value = {FAVORITE: poi(FAVORITE)}
        self.vectors.retrieve.side_effect = StoreUnavailable("qdrant")
        response = self.client.get(f"/users/{USER}/recommendations").json()
        self.assertEqual(response["strategy"], "preferences")
        self.assertEqual(response["degraded_sources"], ["mongodb", "qdrant"])

    def test_postgres_unavailable_returns_service_error(self):
        self.catalog.list_pois.side_effect = StoreUnavailable("postgresql")
        response = self.client.get("/pois")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "postgresql unavailable"})
