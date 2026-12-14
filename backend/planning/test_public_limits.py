from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

from django.db import close_old_connections, connection
from django.test import TransactionTestCase, modify_settings, override_settings
from rest_framework.exceptions import Throttled
from rest_framework.test import APIClient

from planning.models import PublicRequestWindow
from planning.public_limits import check_public_write


@override_settings(PUBLIC_GUEST_LIMITS=True, PUBLIC_WRITE_MINUTE_LIMIT=2, PUBLIC_CHAT_DAILY_LIMIT=1)
class PublicLimitTests(TransactionTestCase):
    def test_guest_creation_uses_the_shared_client_bucket(self):
        url = "/api/v1/planning-sessions/"
        self.assertEqual(APIClient().post(url, {"title": "Missing proxy"}, format="json").status_code, 403)
        for expected in [201, 201, 429]:
            response = APIClient().post(
                url, {"title": "Guest trip"}, format="json", HTTP_X_TRAVELLER_CLIENT_IP="192.0.2.1",
            )
            self.assertEqual(response.status_code, expected)
        self.assertIn("Retry-After", response)
        key = PublicRequestWindow.objects.get().key
        self.assertNotIn("192.0.2.1", key)

    def test_concurrent_instances_cannot_overrun_the_global_chat_budget(self):
        start = Barrier(2)

        def claim(address):
            close_old_connections()
            try:
                start.wait(timeout=5)
                check_public_write(SimpleNamespace(headers={"X-Traveller-Client-IP": address}), chat=True)
                return "accepted"
            except Throttled:
                return "limited"
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, ("192.0.2.1", "192.0.2.2")))
        self.assertCountEqual(results, ["accepted", "limited"])
        self.assertEqual(PublicRequestWindow.objects.get(key="chat-day").count, 1)
        self.assertEqual(PublicRequestWindow.objects.get(key="chat-month").count, 1)

    @modify_settings(MIDDLEWARE={"append": "django.contrib.sessions.middleware.SessionMiddleware"})
    @override_settings(
        ISOLATE_PLANNING_SESSIONS=True,
        SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
        SESSION_COOKIE_NAME="__Host-traveller",
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_SAMESITE="Strict",
    )
    def test_guest_cookie_is_isolated_and_denied_requests_do_not_consume_chat_budget(self):
        creator = APIClient()
        created = creator.post(
            "/api/v1/planning-sessions/", {"title": "Private trip"}, format="json",
            HTTP_X_TRAVELLER_CLIENT_IP="192.0.2.1",
        )
        self.assertEqual(created.status_code, 201)
        cookie = created.cookies["__Host-traveller"]
        self.assertTrue(cookie["secure"])
        self.assertEqual(cookie["samesite"], "Strict")
        messages = f"/api/v1/planning-sessions/{created.data['id']}/messages/"
        stranger = APIClient()
        self.assertEqual(creator.get(messages).status_code, 200)
        self.assertEqual(stranger.get(messages).status_code, 404)
        self.assertEqual(stranger.post(
            messages, {"text": "Nach Lissabon"}, format="json", HTTP_X_TRAVELLER_CLIENT_IP="192.0.2.2",
        ).status_code, 404)
        self.assertFalse(PublicRequestWindow.objects.filter(key="chat-day").exists())

    @override_settings(EXTERNAL_PROVIDERS_DISABLED=True, PUBLIC_GUEST_LIMITS=False)
    def test_provider_kill_switch_keeps_the_session_readable(self):
        client = APIClient()
        created = client.post("/api/v1/planning-sessions/", {"title": "Guest trip"}, format="json")
        messages = f"/api/v1/planning-sessions/{created.data['id']}/messages/"
        self.assertEqual(client.post(messages, {"text": "Nach Lissabon"}, format="json").status_code, 503)
        self.assertEqual(client.get(messages).status_code, 200)
