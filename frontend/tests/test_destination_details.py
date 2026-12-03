import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import httpx
from streamlit.testing.v1 import AppTest

from frontend.api import ApiClient


class DestinationDetailsTests(unittest.TestCase):
    def test_metadata_reviews_and_actions(self):
        destination_id, user, author = (UUID(int=i) for i in range(1, 4))
        destination = {
            "id": str(destination_id), "name": "Porto · Ribeira", "description": "A walk by the Douro.",
            "region": "Norte", "country_code": "PT", "lat": 41.141, "lon": -8.613,
            "rating_average": 4.25, "rating_count": 4, "ratings_updated_at": None,
        }
        stamp = "2026-12-03T08:00:00Z"
        review = {"id": "review", "user_id": str(author), "rating": 5, "comment": "Quiet <b>walk</b>.",
                  "language": "pt", "created_at": stamp}
        user_path = f"/users/{user}"
        favorites = f"{user_path}/favorites/destinations"
        changes = []

        def handle(request):
            path = request.url.path
            if path == f"{favorites}/{destination_id}":
                changes.append(request.method)
                return httpx.Response(204)
            saved = [{**destination, "saved_at": stamp}] if changes and changes[-1] == "PUT" else []
            empty_page = {"items": [], "next_offset": None}
            result = {
                "/destinations": {"items": [destination], "next_offset": None},
                f"/destinations/{destination_id}": {
                    "item": destination, "recent_reviews": [review, {**review, "id": "deleted", "user_id": None}],
                    "reviews_status": "available",
                },
                "/categories": [],
                "/users": empty_page,
                user_path: {"id": str(user), "display_name": "Demo profile", "email": "demo@example.invalid",
                            "created_at": stamp, "updated_at": stamp},
                f"/users/{author}": {"id": str(author), "display_name": "Ana & Rui", "email": "hidden@example.invalid"},
                favorites: {"items": saved, "next_offset": None},
                "/pois": empty_page,
                f"{user_path}/reviews": empty_page,
            }
            return httpx.Response(200, json=result[path])

        original_init = ApiClient.__init__

        def use_transport(client, base_url):
            original_init(client, base_url, transport=httpx.MockTransport(handle))

        def ready(app):
            self.assertFalse(app.exception, str(app.exception))
            self.assertFalse(app.error, str(app.error))

        def open_destination(*, active=True):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
            app.session_state["detail_view"] = "Destination Details"
            app.session_state["selected_destination"] = destination_id
            if active:
                app.query_params["demo"] = str(user)
            app.run()
            ready(app)
            return app

        def click(app, label):
            next(item for item in app.button if item.label == label).click().run()
            ready(app)

        with patch.object(ApiClient, "__init__", use_transport), patch.dict(
            "os.environ", {"TOURISM_API_URL": "http://destination-view.test"}
        ):
            app = open_destination()
            markup = "".join(element.proto.body for element in app.get("html"))
            for value in ("Overview", "4.25", "4 reviews", "41.14100, -8.61300", "Ana &amp; Rui",
                          "Deleted user", "03 Dec 2026", "· PT", "5 / 5", "Quiet &lt;b&gt;walk&lt;/b&gt;."):
                self.assertIn(value, markup)
            self.assertNotIn("hidden@example.invalid", markup)

            app.toggle(key=f"destination_location:{destination_id}").set_value(True).run()
            ready(app)
            click(app, "Save destination")
            click(app, "Remove saved destination")
            self.assertEqual(changes, ["PUT", "DELETE"])
            click(app, "Browse places in this destination")
            self.assertEqual(app.session_state["explore_query"]["destination_id"], destination_id)

            app = open_destination()
            click(app, "Explore this city on the map")
            self.assertEqual(app.session_state["nearby_query"]["destination_id"], str(destination_id))

            app = open_destination()
            click(app, "Write a destination review")
            self.assertEqual(app.radio(key="account_section").value, "Reviews")

            app = open_destination(active=False)
            click(app, "Choose a profile to save this destination")
            self.assertEqual(app.radio(key="navigation").value, "My Account")
