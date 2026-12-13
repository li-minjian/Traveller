"""Tests for the HTTP layer; they need fastapi and httpx and are skipped without them."""

from __future__ import annotations

import importlib.util
import unittest

from tests.helpers import LISBON

HAS_HTTP_TOOLS = bool(importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"))


@unittest.skipUnless(HAS_HTTP_TOOLS, "needs fastapi and httpx")
class AppTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        from main import SEARCH_PATH, create_app
        from places.sample import SampleSearch

        self.client = TestClient(create_app(SampleSearch()))
        self.path = SEARCH_PATH

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "service_id": "places", "sources": ["sample"]})

    def test_search(self):
        response = self.client.post(self.path, json={"kind": "sights", "center": LISBON, "limit": 2})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body["status"], body["kind"], len(body["places"])), ("success", "sights", 2))

    def test_invalid_request(self):
        response = self.client.post(self.path, json={"kind": "sights"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["status"], "invalid_request")


if __name__ == "__main__":
    unittest.main()
