import os
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

from backend.app import schemas
from frontend.api import ApiClient, api_url, demo_users

APP = Path(__file__).resolve().parents[1] / "app.py"


def labeled(elements, label):
    return next(element for element in elements if element.label == label)


@unittest.skipUnless(os.getenv("RUN_FRONTEND_INTEGRATION") == "1", "Requires running FastAPI and the small dataset")
class FrontendLiveTests(unittest.TestCase):
    def test_all_views_against_fastapi(self):
        profiles = demo_users(os.getenv("TOURISM_DEMO_USERS"))
        self.assertTrue(profiles, "Configure at least one seeded demo user for the live test")
        app = AppTest.from_file(str(APP), default_timeout=150).run()
        self.assert_ready(app)
        self.assertIn("Showing 1–8", [caption.value for caption in app.caption])
        app.button(key="explore_query:next").click().run()
        self.assert_ready(app)
        self.assertIn("Showing 9–16", [caption.value for caption in app.caption])

        api = ApiClient(api_url())
        destinations, categories = api.destinations(), api.categories()
        chosen = min(destinations, key=destinations.get)
        place = api.get("/pois", schemas.Page[schemas.Poi], {"destination_id": str(chosen), "limit": 1}).items[0]
        labeled(app.selectbox, "Destination").select(chosen)
        labeled(app.selectbox, "Category").select(place.category_id)
        labeled(app.button, "Apply filters").click().run()
        self.assert_ready(app)
        labeled(app.button, "View details").click().run()
        self.assert_ready(app)
        self.assertEqual(app.session_state["detail_view"], "POI Details")
        self.assertIn("Recent reviews", [header.value for header in app.subheader])
        self.assertTrue(any("Latitude" in caption.value for caption in app.caption))

        app.radio(key="navigation").set_value("Nearby Places").run()
        self.assert_ready(app)
        self.assertFalse(any(field.label == "Latitude" for field in app.number_input))
        porto = next(identifier for identifier, name in destinations.items() if name.startswith("Porto"))
        app.selectbox(key="map:city").select(porto).run()
        self.assert_ready(app)
        self.assertEqual(app.session_state["nearby_query"]["destination_id"], str(porto))
        self.assertNotIn("lat", app.session_state["nearby_query"])
        app.selectbox(key="map:centre").select("Around city centre").run()
        self.assert_ready(app)
        self.assertTrue(any("away" in caption.value for caption in app.caption))
        self.assertFalse(any(field.label == "Latitude" for field in app.number_input))
        app.selectbox(key="map:centre").select("Custom location").run()
        self.assert_ready(app)
        self.assertIsNotNone(app.number_input(key="map:lat"))
        labeled(app.button, "Reset filters").click().run()
        self.assert_ready(app)
        self.assertEqual(app.session_state["nearby_query"], {"offset": 0})
        self.assertFalse(app.number_input)

        app.radio(key="navigation").set_value("Semantic Search").run()
        app.checkbox(key="semantic_geo").check().run()
        app.text_input(key="semantic_text").set_value("Museus tranquilos no Porto")
        labeled(app.button, "Search").click().run()
        self.assert_ready(app)
        self.assertTrue(any("Similarity" in caption.value for caption in app.caption))

        app.radio(key="navigation").set_value("For You").run()
        app.query_params["demo"] = str(next(iter(profiles.values())))
        app.run()
        labeled(app.button, "Get recommendations").click().run()
        self.assert_ready(app)
        self.assertTrue(any("Strategy · Personalized" in item.value for item in app.markdown))
        labeled(app.button, "Clear selection").click().run()
        self.assert_ready(app)
        self.assertFalse(any("Strategy" in item.value for item in app.markdown))

    def assert_ready(self, app):
        self.assertFalse(app.exception, str(app.exception))
        self.assertFalse(app.error, str(app.error))
