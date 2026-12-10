from django.test import TestCase, override_settings

from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"])
class FamilyWeb(TestCase):
    def test_public_shell_and_assets(self):
        page = self.client.get("/")
        self.assertContains(page, "登录你的空间")
        self.assertNotContains(page, "空间导航")
        self.assertIn("no-store", page["Cache-Control"])
        self.assertIn("frame-ancestors 'none'", page["Content-Security-Policy"])
        for name, mime in (("style.css", "text/css"), ("app.js", "text/javascript"),
                           ("personal.js", "text/javascript"), ("availability.js", "text/javascript")):
            asset = self.client.get("/web/" + name)
            self.assertEqual(asset.status_code, 200)
            self.assertIn(mime, asset["Content-Type"])
        self.assertEqual(self.client.get("/web/settings.py").status_code, 404)
        self.assertEqual(self.client.post("/").status_code, 405)

    def test_signed_in_shell_and_logout(self):
        space = provision("family-shell")
        self.client.force_login(space.owner)
        page = self.client.get("/")
        self.assertContains(page, 'data-user="family-shell"')
        self.assertContains(page, "空间导航")
        self.client.post("/api/logout", {}, content_type="application/json")
        self.assertContains(self.client.get("/"), "登录你的空间")
        self.assertEqual(self.client.get("/api/me").status_code, 401)
