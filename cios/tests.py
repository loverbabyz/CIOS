import io
import json
import uuid
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase, override_settings

from .models import AuditEvent, Resource, Space


PASSWORD = "fixture-only-password-2947"


def provision(name):
    with patch("cios.management.commands.provision.getpass", return_value=PASSWORD):
        call_command("provision", name, stdout=io.StringIO())
    return Space.objects.get(owner__username=name)


def collection(space):
    return f"/api/spaces/{space}/resources"


@override_settings(ALLOWED_HOSTS=["testserver"])
class Boundaries(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = provision("synthetic-alice")
        cls.b = provision("synthetic-bob")

    def authenticated(self, space):
        client = Client(enforce_csrf_checks=True)
        csrf = client.get("/api/session").json()["csrfToken"]
        response = client.post("/api/login", {"username": space.owner.username, "password": PASSWORD},
                               content_type="application/json", HTTP_X_CSRFTOKEN=csrf)
        self.event(response, 200, "session.login", space.owner)
        client.defaults["HTTP_X_CSRFTOKEN"] = response.json()["csrfToken"]
        return client

    def event(self, response, status, action, actor=None):
        self.assertEqual(response.status_code, status, response.content)
        self.assertIn("no-store", response["Cache-Control"])
        event = AuditEvent.objects.get(pk=response["X-Audit-ID"])
        self.assertEqual((event.action, event.status, event.actor), (action, status, actor))
        return event

    def new_resource(self, client, space, text):
        response = client.post(collection(space.pk), {"text": text}, content_type="application/json")
        event = self.event(response, 201, "resource.create", space.owner)
        self.assertEqual(event.space_ref, space.pk)
        self.assertEqual(str(event.resource_ref), response.json()["id"])
        return response.json()["id"]

    def test_bidirectional_read_list_create_and_identifiers(self):
        clients = [self.authenticated(space) for space in (self.a, self.b)]
        ids = [self.new_resource(client, space, "synthetic " + space.owner.username)
               for client, space in zip(clients, (self.a, self.b))]
        for i, (own, other) in enumerate([(self.a, self.b), (self.b, self.a)]):
            client = clients[i]
            own_url, other_url = collection(own.pk), collection(other.pk)
            with self.subTest(user=own.owner.username):
                self.assertEqual(client.get("/api/me").json(), {"space": str(own.pk)})
                self.assertEqual(client.get(own_url).json(), {"ids": [ids[i]]})
                read = client.get(f"{own_url}/{ids[i]}")
                self.event(read, 200, "resource.read", own.owner)
                self.assertEqual(read.json()["text"], "synthetic " + own.owner.username)
                missing = client.get(f"{own_url}/{uuid.uuid4()}")
                self.assertEqual(missing.json(), {"error": "not_found"})
                for url, resource in [(own_url, ids[1-i]), (other_url, ids[i]), (other_url, ids[1-i])]:
                    denied = client.get(f"{url}/{resource}")
                    event = self.event(denied, 404, "resource.read", own.owner)
                    self.assertEqual(str(event.resource_ref), resource)
                    self.assertEqual(denied.content, missing.content)
                    self.assertEqual(denied["Content-Type"], missing["Content-Type"])
                for url in (other_url, collection(uuid.uuid4())):
                    denied = client.get(url)
                    self.event(denied, 404, "resource.list", own.owner)
                    self.assertEqual(denied.content, missing.content)
                    denied = client.post(url, {"text": "synthetic"}, content_type="application/json")
                    self.event(denied, 404, "resource.create", own.owner)
                    self.assertEqual(denied.content, missing.content)
        self.assertEqual(Resource.objects.count(), 2)

    def test_untrusted_parameters_and_unsupported_writes(self):
        client = self.authenticated(self.a)
        url = collection(self.a.pk)
        other_item = Resource.objects.create(space=self.b, text="synthetic original")
        for field, value in [("owner", self.b.owner.pk), ("space", str(self.b.pk)), ("id", str(other_item.pk))]:
            response = client.post(url, {"text": "synthetic", field: value}, content_type="application/json")
            self.event(response, 400, "resource.create", self.a.owner)
            self.event(client.get(url, {field: value}), 400, "resources", self.a.owner)
        self.event(client.get(collection(self.b.pk), HTTP_X_USER_ID=str(self.b.owner.pk)),
                   404, "resource.list", self.a.owner)
        for method in ("put", "patch", "delete"):
            denied = getattr(client, method)(f"{collection(self.b.pk)}/{other_item.pk}")
            event = self.event(denied, 405, "resource.read", self.a.owner)
            self.assertEqual(event.method, method.upper())
        self.assertEqual(list(Resource.objects.values_list("text", flat=True)), ["synthetic original"])

    def test_unauthenticated_invalid_session_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        url = collection(self.a.pk)
        csrf = client.get("/api/session").json()["csrfToken"]
        for route in ("/api/me", url, f"{url}/{uuid.uuid4()}"):
            self.assertEqual(client.get(route).status_code, 401)
        self.event(client.post(url, {"text": "fixture"}, content_type="application/json",
                               HTTP_X_CSRFTOKEN=csrf), 401, "resources")
        client.cookies[settings.SESSION_COOKIE_NAME] = "synthetic-invalid-session"
        self.event(client.get("/api/me"), 401, "space.me")
        client = self.authenticated(self.a)
        del client.defaults["HTTP_X_CSRFTOKEN"]
        response = client.post(url, {"text": "fixture"}, content_type="application/json")
        self.event(response, 403, "csrf.deny", self.a.owner)
        self.assertFalse(Resource.objects.exists())

    def test_login_enumeration_and_revoked_session(self):
        client = Client(enforce_csrf_checks=True)
        csrf = client.get("/api/session").json()["csrfToken"]
        for username in (self.a.owner.username, "synthetic-absent"):
            response = client.post("/api/login", {"username": username, "password": "invalid"},
                                   content_type="application/json", HTTP_X_CSRFTOKEN=csrf)
            self.event(response, 401, "session.login")
            self.assertEqual(response.json(), {"error": "authentication_required"})
        logged_in = self.authenticated(self.a)
        old_cookie = logged_in.cookies[settings.SESSION_COOKIE_NAME].value
        self.event(logged_in.post("/api/logout"), 200, "session.logout", self.a.owner)
        client.cookies[settings.SESSION_COOKIE_NAME] = old_cookie
        self.event(client.get("/api/me"), 401, "space.me")

    def test_staff_status_does_not_grant_content_access(self):
        user = self.a.owner
        user.is_staff = user.is_superuser = True
        user.save()
        self.event(self.authenticated(self.a).get(collection(self.b.pk)), 404, "resource.list", user)

    def test_storage_constraints_and_provisioning(self):
        self.assertNotEqual(self.a.pk, self.b.pk)
        self.assertTrue(self.a.owner.check_password(PASSWORD))
        self.assertNotEqual(self.a.owner.password, PASSWORD)
        with self.assertRaises(CommandError):
            provision(self.a.owner.username)
        self.assertEqual(get_user_model().objects.count(), 2)
        self.assertEqual(Space.objects.count(), 2)
        self.assertEqual(AuditEvent.objects.filter(action="account.provision").count(), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Space.objects.create(owner=self.a.owner)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Resource.objects.create(space_id=uuid.uuid4(), text="synthetic orphan")
            connection.check_constraints()

    def test_resource_creation_rolls_back_on_audit_failure(self):
        client = self.authenticated(self.a)
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("synthetic failure")):
            with self.assertRaises(IntegrityError):
                client.post(collection(self.a.pk), {"text": "synthetic"}, content_type="application/json")
        self.assertFalse(Resource.objects.exists())

    def test_audit_contains_metadata_only(self):
        client = self.authenticated(self.a)
        marker = "synthetic-private-text"
        self.new_resource(client, self.a, marker)
        rows = json.dumps(list(AuditEvent.objects.values()), default=str)
        for secret in (marker, PASSWORD, client.cookies[settings.SESSION_COOKIE_NAME].value,
                       client.defaults["HTTP_X_CSRFTOKEN"]):
            self.assertNotIn(secret, rows)
