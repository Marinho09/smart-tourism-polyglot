import os
import unittest
from pathlib import Path
from uuid import uuid4

from streamlit.testing.v1 import AppTest

from backend.app import schemas
from frontend.api import ApiClient, api_url

APP = Path(__file__).resolve().parents[1] / "app.py"


def labeled(elements, label):
    return next(element for element in elements if element.label == label)


@unittest.skipUnless(os.getenv("RUN_ACCOUNT_INTEGRATION") == "1", "Requires the isolated API and seeded small data")
class AccountLiveTests(unittest.TestCase):
    def assert_ready(self, app):
        self.assertFalse(app.exception, str(app.exception))
        self.assertFalse(app.error, str(app.error))

    def test_account_views_write_through_fastapi(self):
        api = ApiClient(api_url())
        app = AppTest.from_file(str(APP), default_timeout=60).run()
        app.radio(key="navigation").set_value("My Account").run()
        app.text_input(key="create:name").set_value("Streamlit workflow")
        app.text_input(key="create:email").set_value(f"{uuid4().hex}@example.invalid")
        labeled(app.button, "Create profile").click().run()
        self.assert_ready(app)
        user = app.session_state["active_demo_user"]
        path = f"/users/{user}"
        app.text_input(key=f"profile:{user}:name").set_value("Updated Streamlit workflow")
        labeled(app.button, "Save profile").click().run()
        self.assert_ready(app)
        self.assertEqual(api.get(path, schemas.Profile).display_name, "Updated Streamlit workflow")

        app.radio(key="account_section").set_value("Preferences").run()
        category = next(iter(api.categories()))
        labeled(app.multiselect, "Preferred categories").set_value([category])
        labeled(app.button, "Save preferences").click().run()
        self.assert_ready(app)
        self.assertEqual(api.get(f"{path}/preferences", schemas.Preferences).category_ids, [category])

        app.radio(key="account_section").set_value("Destination favourites").run()
        destination = next(iter(api.destinations()))
        labeled(app.selectbox, "Destination to save").select(destination)
        labeled(app.button, "Save destination").click().run()
        self.assert_ready(app)
        favorites = api.get(f"{path}/favorites/destinations", schemas.Page[schemas.FavoriteDestination])
        self.assertEqual([row.id for row in favorites.items], [destination])
        labeled(app.button, "Remove from favourites").click().run()
        self.assert_ready(app)
        self.assertFalse(api.get(f"{path}/favorites/destinations", schemas.Page[schemas.FavoriteDestination]).items)

        app.radio(key="navigation").set_value("Explore").run()
        labeled(app.button, "View details").click().run()
        labeled(app.button, "Record this POI view").click().run()
        self.assert_ready(app)
        app.radio(key="navigation").set_value("My Account").run()
        app.radio(key="account_section").set_value("Activity history").run()
        self.assert_ready(app)
        events = api.get(f"{path}/activity", schemas.Page[schemas.ActivityEvent]).items
        self.assertEqual(events[0].event_type, "poi_view")
        self.assertTrue(any("POI view" in element.value for element in app.text))

        app.radio(key="account_section").set_value("Reviews").run()
        app.radio(key=f"review:target:{user}").set_value("destination").run()
        labeled(app.selectbox, "Destination").select(destination)
        labeled(app.text_area, "Review").set_value("A review from Streamlit.")
        labeled(app.button, "Publish review").click().run()
        self.assert_ready(app)
        review, = api.get(f"{path}/reviews", schemas.Page[schemas.ManagedReview]).items
        self.assertEqual((review.target_type, review.target_id), ("destination", destination))
        app.text_area(key=f"edit:{review.id}:comment").set_value("Updated from Streamlit.")
        labeled(app.button, "Save changes").click().run()
        self.assert_ready(app)
        self.assertEqual(api.get(f"{path}/reviews", schemas.Page[schemas.ManagedReview]).items[0].comment,
                         "Updated from Streamlit.")
        app.checkbox(key=f"confirm:{review.id}").check().run()
        labeled(app.button, "Delete review").click().run()
        self.assert_ready(app)
        self.assertFalse(api.get(f"{path}/reviews", schemas.Page[schemas.ManagedReview]).items)
