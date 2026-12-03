import unittest
from types import SimpleNamespace
from uuid import UUID

import httpx

from backend.app import schemas
from frontend.app import map_points
from frontend.api import (
    ApiClient, ApiError, api_url, demo_users, distance_text, filters, geo_params, option_labels, previous_offset,
    rating_text, require_uuid, search_text,
)

ID = UUID(int=1)


class HelperTests(unittest.TestCase):
    def test_map_points_preserve_api_latitude_and_longitude(self):
        places = [SimpleNamespace(lat=41.15, lon=-8.61), SimpleNamespace(lat=32.65, lon=-16.91)]
        self.assertEqual(map_points(places), [{"lat": 41.15, "lon": -8.61}, {"lat": 32.65, "lon": -16.91}])

    def test_api_url_and_uuid_reject_unsafe_inputs(self):
        self.assertEqual(api_url(" https://localhost:9000/api/ "), "https://localhost:9000/api")
        for value in ("file:///tmp/api", "https://admin:secret@localhost/", "https://localhost/?key=secret",
                      "http://localhost:invalid"):
            with self.subTest(value=value), self.assertRaises(ApiError):
                api_url(value)
        self.assertEqual(require_uuid(f" {ID} "), ID)
        with self.assertRaises(ApiError):
            require_uuid("../pois")

    def test_filters_search_and_distance(self):
        self.assertEqual(filters(None, None), {})
        self.assertEqual(filters(1, ID), {"category_id": 1, "destination_id": str(ID)})
        self.assertEqual(geo_params(41.15, -8.61, 2.5), {"lat": 41.15, "lon": -8.61, "radius_m": 2500})
        for args in ((91, 0, 5), (0, 181, 5), (0, 0, 0), (0, 0, 501), (0, float("nan"), 1)):
            with self.subTest(args=args), self.assertRaises(ApiError):
                geo_params(*args)
        self.assertEqual(search_text("  praias tranquilas  "), "praias tranquilas")
        for text in (" ", "x" * 501):
            with self.assertRaises(ApiError):
                search_text(text)
        self.assertEqual((distance_text(340), distance_text(1400)), ("340 m", "1.40 km"))
        self.assertEqual((previous_offset(0), previous_offset(16)), (0, 8))

    def test_profile_configuration_and_ratings(self):
        self.assertEqual(demo_users(None), {})
        self.assertEqual(demo_users(f'{{"Demo": "{ID}"}}'), {"Demo": ID})
        for text in ('{"Demo": "wrong"}', "[]", '{"": 1}'):
            with self.assertRaises(ApiError):
                demo_users(text)
        self.assertEqual(rating_text(None, 0), "No ratings yet")
        self.assertEqual(rating_text(4.5, 1), "4.50 / 5 · 1 review")

    def test_duplicate_destination_names_are_distinguishable(self):
        labels = option_labels({UUID(int=0): "Porto", UUID(int=1 << 127): "Porto", ID: "Braga"})
        self.assertNotEqual(labels[UUID(int=0)], labels[UUID(int=1 << 127)])
        self.assertEqual(labels[ID], "Braga")


class HttpTests(unittest.TestCase):
    def client(self, handler):
        return ApiClient("http://api.test/v1", transport=httpx.MockTransport(handler))

    def test_validated_response_and_preserved_query_encoding(self):
        def handler(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.path, "/v1/search/semantic")
            self.assertEqual(request.url.params["q"], "Praias no Porto & arredores")
            self.assertNotIn("api-key", request.headers)
            return httpx.Response(200, json=[])

        self.assertEqual(self.client(handler).get("/search/semantic", list[schemas.RankedPoi],
                                                  {"q": "Praias no Porto & arredores"}), [])

    def test_error_bodies_and_upstream_details_are_never_shown(self):
        for status, expected in ((404, "unavailable"), (422, "rejected"), (503, "temporarily unavailable"),
                                 (500, "could not complete")):
            with self.subTest(status=status), self.assertRaises(ApiError) as caught:
                self.client(lambda request: httpx.Response(status, json={"detail": "internal password=private"})).get(
                    "/pois", schemas.Page[schemas.Poi],
                )
            self.assertIn(expected, str(caught.exception))
            self.assertNotIn("private", str(caught.exception))

    def test_malformed_and_timeout_responses(self):
        for response in (httpx.Response(200, text="proxy internal info"), httpx.Response(200, json={"items": [8]})):
            with self.assertRaisesRegex(ApiError, "unexpected response"):
                self.client(lambda request: response).get("/pois", schemas.Page[schemas.Poi])

        def timeout(request):
            raise httpx.ReadTimeout("internal server address", request=request)

        with self.assertRaisesRegex(ApiError, "^The request timed out"):
            self.client(timeout).get("/pois", schemas.Page[schemas.Poi])

    def test_destination_metadata_follows_pages_and_stops_on_bad_offsets(self):
        def row(identifier, name):
            return {"id": str(identifier), "name": name, "description": None, "region": "Norte",
                    "country_code": "PT", "rating_count": 0, "rating_average": None,
                    "ratings_updated_at": None, "lat": None, "lon": None}

        def handler(request):
            offset = int(request.url.params["offset"])
            if offset == 0:
                return httpx.Response(200, json={"items": [row(ID, "Porto")], "next_offset": 1})
            return httpx.Response(200, json={"items": [row(UUID(int=2), "Braga")], "next_offset": None})

        self.assertEqual(self.client(handler).destinations(), {ID: "Porto", UUID(int=2): "Braga"})
        with self.assertRaisesRegex(ApiError, "invalid destination pagination"):
            self.client(lambda request: httpx.Response(200, json={"items": [row(ID, "Porto")], "next_offset": 0})).destinations()
