from django.test import TestCase, override_settings

from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"])
class ServiceBoundary(TestCase):
    def test_only_json_routes_are_mounted(self):
        for path in ("/", "/workbench/", "/web/app.js", "/client/start.js", "/app/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"error": "not_found"})
            self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    def test_identity_is_available_only_through_the_authenticated_service(self):
        space = provision("family-shell")
        self.client.force_login(space.owner)
        self.assertEqual(self.client.get("/api/session").json()["username"], "family-shell")
        self.assertEqual(self.client.get("/workbench/").json(), {"error": "not_found"})
        self.client.post("/api/logout", {}, content_type="application/json")
        self.assertEqual(self.client.get("/api/session").json()["username"], "")
        self.assertEqual(self.client.get("/api/me").status_code, 401)
