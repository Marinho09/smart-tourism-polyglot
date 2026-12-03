import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import httpx
from streamlit.testing.v1 import AppTest

from frontend.api import ApiClient


APP = Path(__file__).resolve().parents[1] / "app.py"
USER = UUID("12345678-0000-4000-8000-000000000001")
OTHER = UUID("12345679-0000-4000-8000-000000000002")


class AccountViewTests(unittest.TestCase):
    def test_my_account_renders_picker_and_forms(self):
        user_path = f"/users/{USER}"
        demo_user = {"id": str(USER), "display_name": "Demo Visitor"}
        other_user = {"id": str(OTHER), "display_name": "Another Visitor"}
        responses = {
            "/destinations": {"items": [], "next_offset": None},
            "/categories": [{"id": 1, "slug": "museums", "name": "Museums"}],
            "/users": {"items": [demo_user, other_user], "next_offset": None},
            user_path: {
                **demo_user,
                "email": "visitor@example.test",
                "created_at": "2026-12-03T10:00:00Z",
                "updated_at": "2026-12-03T10:00:00Z",
            },
            f"{user_path}/preferences": {"category_ids": [1]},
            f"{user_path}/favorites/destinations": {"items": [], "next_offset": None},
            f"{user_path}/activity": {"items": [], "next_offset": None},
            f"{user_path}/reviews": {"items": [], "next_offset": None},
            f"{user_path}/recommendations": {"strategy": "personalized", "items": [], "degraded_sources": []},
            f"/users/{OTHER}/preferences": {"category_ids": []},
            f"/users/{OTHER}/recommendations": {"strategy": "popular", "items": [], "degraded_sources": []},
        }
        responses[f"/users/{OTHER}"] = {**responses[user_path], **other_user}

        def handle(request):
            self.assertEqual(request.method, "GET")
            return httpx.Response(200, json=responses[request.url.path])

        original_init = ApiClient.__init__

        def use_mock_transport(client, base_url):
            original_init(client, base_url, transport=httpx.MockTransport(handle))

        app = AppTest.from_file(str(APP))
        app.session_state["navigation"] = "My Account"
        with patch.object(ApiClient, "__init__", use_mock_transport), patch.dict(
            "os.environ", {"TOURISM_API_URL": "http://account-view.test"}
        ):
            app.run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertEqual(app.selectbox(key="account_picker").options,
                             ["Choose a profile", "Demo Visitor", "Another Visitor"])
            self.assertEqual(app.text_input(key="create:name").value, "")
            self.assertEqual(app.text_input(key="create:email").value, "")
            self.assertIn("Create profile", [button.label for button in app.button])

            app.selectbox(key="account_picker").select(str(USER))
            next(button for button in app.button if button.label == "Use demo profile").click().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertEqual(app.session_state["active_demo_user"], USER)
            self.assertEqual(app.text_input(key=f"profile:{USER}:name").value, "Demo Visitor")
            self.assertEqual(app.text_input(key=f"profile:{USER}:email").value, "visitor@example.test")
            self.assertIn("Save profile", [button.label for button in app.button])

            app.radio(key="account_section").set_value("Preferences").run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertEqual(app.multiselect[0].value, [1])
            self.assertIn("Save preferences", [button.label for button in app.button])

            for section, label in (
                ("Destination favourites", "Save destination"),
                ("Activity history", "Next page"),
                ("Reviews", "Publish review"),
            ):
                with self.subTest(section=section):
                    app.radio(key="account_section").set_value(section).run()
                    self.assertFalse(app.exception)
                    self.assertFalse(app.error)
                    self.assertIn(label, [button.label for button in app.button])

            # A fresh Streamlit session emulates reloading the current browser URL.
            fresh = AppTest.from_file(str(APP))
            fresh.query_params.update(app.query_params)
            fresh.session_state["navigation"] = "For You"
            fresh.run()
            self.assertFalse(fresh.exception)
            self.assertFalse(fresh.error)
            self.assertEqual(fresh.session_state["active_demo_user"], USER)
            self.assertIn("Demo Visitor", [item.value for item in fresh.text])
            next(button for button in fresh.button if button.label == "Get recommendations").click().run()
            self.assertEqual(fresh.session_state["recommendations"][0], str(USER))

            next(button for button in fresh.button if button.label == "Switch profile").click().run()
            fresh.selectbox(key="account_picker").select(str(OTHER))
            next(button for button in fresh.button if button.label == "Use demo profile").click().run()
            self.assertFalse(fresh.exception)
            self.assertFalse(fresh.error)
            self.assertIn("Another Visitor", [item.value for item in fresh.text])
            self.assertNotIn("recommendations", fresh.session_state)
            fresh.radio(key="navigation").set_value("For You").run()
            next(button for button in fresh.button if button.label == "Get recommendations").click().run()
            self.assertEqual(fresh.session_state["recommendations"][0], str(OTHER))
            self.assertEqual(fresh.session_state["recommendations"][1].strategy, "popular")
            next(button for button in fresh.button if button.label == "Clear selection").click().run()
            self.assertNotIn("recommendations", fresh.session_state)
            self.assertNotIn("demo", fresh.query_params)
