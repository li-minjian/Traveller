"""HTTP layer (FastAPI). Skipped if FastAPI is not installed (pip install -r requirements.txt httpx)."""

import importlib.util
import unittest

from .helpers import request_body

HAS_FASTAPI = bool(importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"))


@unittest.skipUnless(HAS_FASTAPI, "fastapi/httpx not installed")
class AppTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        from adapters.google_routes import GoogleRoutesAdapter
        from main import create_app
        from transit_request.search import TransitSearch

        from .test_transit_search import FakeTransport

        self.client = TestClient(create_app(TransitSearch(GoogleRoutesAdapter("key", transport=FakeTransport()))))

    def test_health(self):
        body = self.client.get("/health").json()
        self.assertEqual((body["status"], body["service_id"], body["providers"]), ("ok", "transit", ["google-routes"]))

    def test_search_endpoint(self):
        response = self.client.post("/api/v1/journey-searches/", json=request_body())
        self.assertEqual((response.status_code, response.json()["status"]), (200, "success"))
        response = self.client.post("/api/v1/journey-searches/", json={})
        self.assertEqual(response.status_code, 400)
