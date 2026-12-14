"""Tests for the tools. No network and no MCP: the two services are functions with fixed answers."""

from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import tools  # noqa: E402

SETTINGS = tools.Settings(places_url="http://places:8000/", planner_url="http://planner:8001", timeout_seconds=7)
HOTEL = {
    "id": "osm-N301", "kind": "accommodation", "name": "Hotel do Chiado", "category": "hotel",
    "coordinates": {"latitude": 38.7108, "longitude": -9.1392}, "distance_m": 210, "stars": 4.0,
    "website": "https://example.org/chiado", "sources": ["openstreetmap"], "internal": "not for the model",
}


def service(status, body):
    calls = []

    def post(url, payload, timeout):
        calls.append({"url": url, "body": payload, "timeout": timeout})
        return status, body

    post.calls = calls
    return post


class SearchPlacesTests(unittest.TestCase):
    def search(self, post, **arguments):
        arguments = {"kind": "accommodation", "latitude": 38.7103, "longitude": -9.1369, **arguments}
        return tools.search_places(SETTINGS, post=post, **arguments)

    def test_asks_the_places_service_and_passes_the_places_on(self):
        post = service(200, {"status": "success", "places": [HOTEL], "total": 14, "offset": 0, "has_more": True,
                             "radius_km": 1.5})
        answer = self.search(post, category="hotel", min_stars=4, radius_km=2)
        [call] = post.calls
        self.assertEqual((call["url"], call["timeout"]), ("http://places:8000/api/v1/place-searches/", 7))
        self.assertEqual(call["body"], {
            "kind": "accommodation", "center": {"latitude": 38.7103, "longitude": -9.1369}, "limit": 6,
            "offset": 0, "language": "de", "radius_km": 2.0, "category": "hotel", "min_stars": 4.0,
        })
        self.assertEqual((answer["status"], answer["total"], answer["has_more"]), ("ok", 14, True))
        # The radius the service used comes back, so the map can show the area.
        self.assertEqual(answer["radius_km"], 1.5)
        self.assertEqual(answer["places"][0]["name"], "Hotel do Chiado")
        # Only the agreed fields leave the tool, each of them present.
        self.assertEqual(set(answer["places"][0]), set(tools.PLACE_FIELDS))
        # The model is told what the data cannot say.
        self.assertIn("no room prices, no free rooms and no ratings", answer["notes"])
        # What was asked comes back, so the same search can be continued.
        self.assertEqual(answer["query"]["category"], "hotel")
        self.assertNotIn("language", answer["query"])
        # In the arguments of the tool itself, so the same search can be called again as it is.
        self.assertTrue({"kind", "latitude", "longitude"} <= set(answer["query"]))
        self.assertFalse({"center", "limit", "offset"} & set(answer["query"]))

    def test_the_next_places_of_the_same_search(self):
        post = service(200, {"status": "success", "places": [HOTEL], "total": 14, "offset": 6, "has_more": True})
        answer = self.search(post, offset=6, exclude_ids=["osm-N1", "osm-N2"])
        self.assertEqual((post.calls[0]["body"]["offset"], post.calls[0]["body"]["exclude_ids"]),
                         (6, ["osm-N1", "osm-N2"]))
        self.assertEqual(answer["offset"], 6)

    def test_wishes_that_do_not_fit_the_kind_are_left_out(self):
        post = service(200, {"status": "no_results", "places": []})
        self.search(post, kind="restaurants", category="hotel", min_stars=4, cuisine="italian")
        body = post.calls[0]["body"]
        self.assertEqual(body["cuisine"], "italian")
        self.assertNotIn("category", body)
        self.assertNotIn("min_stars", body)
        self.search(post, kind="sights", cuisine="italian")
        self.assertNotIn("cuisine", post.calls[1]["body"])

    def test_values_are_kept_inside_what_the_service_accepts(self):
        post = service(200, {"status": "no_results", "places": []})
        self.search(post, limit=50, offset=-3, radius_km=500, min_stars=9)
        body = post.calls[0]["body"]
        self.assertEqual((body["limit"], body["offset"], body["radius_km"], body["min_stars"]), (10, 0, 20.0, 5.0))

    def test_wrong_kind_or_category_is_an_answer_not_a_request(self):
        post = service(200, {})
        self.assertEqual(self.search(post, kind="bars")["status"], "invalid")
        self.assertEqual(self.search(post, category="tent")["status"], "invalid")
        self.assertEqual(post.calls, [])

    def test_nothing_found(self):
        answer = self.search(service(200, {"status": "no_results", "places": [], "total": 0, "has_more": False}))
        self.assertEqual((answer["status"], answer["places"], answer["has_more"]), ("no_results", [], False))

    def test_a_service_that_does_not_answer_is_said_so(self):
        for status, body in ((None, None), (502, None), (200, {"oops": 1}), (200, {"status": "unavailable", "places": []})):
            with self.subTest(status=status, body=body):
                answer = self.search(service(status, body))
                self.assertEqual((answer["status"], answer["places"]), ("unavailable", []))
                self.assertIn("cannot be reached", answer["message"])

    def test_a_rejected_search_names_the_field(self):
        body = {"errors": [{"fields": {"offset": "Must be a whole number from 0 to 200."}}]}
        answer = self.search(service(400, body))
        self.assertEqual(answer["status"], "invalid")
        self.assertIn("offset", answer["message"])

    def test_the_notes_differ_by_kind(self):
        post = service(200, {"status": "success", "places": [HOTEL]})
        self.assertIn("how well known", self.search(post, kind="sights")["notes"])
        self.assertIn("no ratings and no prices", self.search(post, kind="restaurants")["notes"])


class FindLocationTests(unittest.TestCase):
    def test_private_planner_receives_identity_for_its_origin(self):
        origin = "https://traveller-journey-planner-95404614849.europe-west1.run.app"
        payload = io.BytesIO(json.dumps({"status": "ok", "results": []}).encode())
        payload.status = 200
        runtime = tools.Settings(planner_url=origin, use_cloud_run_iam=True)
        with patch("tools.urllib.request.urlopen", side_effect=[io.BytesIO(b"planner-test-token"), payload]) as opener:
            self.assertEqual(tools.find_location(runtime, query="Alfama")["status"], "no_results")
        identity, planner = (call.args[0] for call in opener.call_args_list)
        self.assertEqual(parse_qs(urlsplit(identity.full_url).query), {"audience": [origin]})
        self.assertEqual(planner.unredirected_hdrs.get("Authorization"), "Bearer planner-test-token")

    def test_asks_the_address_search_of_the_planner(self):
        post = service(200, {"status": "ok", "results": [
            {"label": "Alfama, Lisboa", "latitude": 38.7118, "longitude": -9.13, "source": "photon"},
            {"label": "Alfama, Braga", "latitude": 41.5, "longitude": -8.4},
            {"label": "broken"},
            {"label": "3", "latitude": 1, "longitude": 1}, {"label": "4", "latitude": 2, "longitude": 2},
        ]})
        answer = tools.find_location(SETTINGS, query="  Alfama ", near="Lissabon", post=post)
        self.assertEqual(post.calls[0]["url"], "http://planner:8001/geocode")
        self.assertEqual(post.calls[0]["body"], {"query": "Alfama", "near": "Lissabon"})
        self.assertEqual(answer["status"], "ok")
        # At most three matches, without what the model does not need.
        self.assertEqual(answer["results"], [
            {"label": "Alfama, Lisboa", "latitude": 38.7118, "longitude": -9.13},
            {"label": "Alfama, Braga", "latitude": 41.5, "longitude": -8.4},
            {"label": "3", "latitude": 1, "longitude": 1},
        ])

    def test_nothing_found_and_no_answer(self):
        self.assertEqual(tools.find_location(SETTINGS, query="Xyz", post=service(200, {"status": "no_results", "results": []})),
                         {"status": "no_results", "results": []})
        for status, body in ((None, None), (500, None), (200, {"status": "error", "results": []})):
            self.assertEqual(tools.find_location(SETTINGS, query="Xyz", post=service(status, body))["status"], "unavailable")

    def test_an_empty_query_asks_nobody(self):
        post = service(200, {})
        self.assertEqual(tools.find_location(SETTINGS, query="  ", post=post)["status"], "invalid")
        self.assertEqual(post.calls, [])


if __name__ == "__main__":
    unittest.main()
