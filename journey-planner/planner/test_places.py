"""Tests for sights and restaurants. No network: the Places Service is a function with fixed answers."""

import json
from io import BytesIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient

from planner.providers import ProviderError, get_places
from planner.providers.place_search import DummyPlaces, PlacesServiceClient

LISBON = {"latitude": 38.7103, "longitude": -9.1369}
PLACE = {
    "id": "osm-W102", "kind": "sight", "name": "Castelo de São Jorge", "category": "attraction",
    "coordinates": {"latitude": 38.7139, "longitude": -9.1335}, "distance_m": 500,
    "description": "Das Castelo de São Jorge ist eine Festungsanlage.", "popularity": 30,
    "sources": ["openstreetmap", "wikidata", "wikipedia"],
}


def service(status, body):
    calls = []

    def opener(url, payload, timeout):
        calls.append({"url": url, "body": payload})
        return status, body

    opener.calls = calls
    return opener


class DummyTests(SimpleTestCase):
    def test_places_sit_around_the_centre_and_are_marked(self):
        places = DummyPlaces().search("sights", LISBON)
        self.assertEqual([place["name"] for place in places],
                         ["Beispiel-Burg", "Beispiel-Museum", "Beispiel-Aussichtspunkt"])
        self.assertTrue(all(place["sources"] == ["dummy"] for place in places))
        self.assertTrue(all(0 < place["distance_m"] < 1000 for place in places))
        self.assertEqual(places, DummyPlaces().search("sights", LISBON))

    def test_accommodation_has_stars_but_no_price(self):
        places = DummyPlaces().search("accommodation", LISBON)
        self.assertEqual([(place["name"], place["category"], place["stars"]) for place in places],
                         [("Hotel Beispiel", "hotel", 4.0), ("Beispiel-Hostel", "hostel", None),
                          ("Pension Beispiel", "guest_house", 2.0)])
        self.assertTrue(all(place["kind"] == "accommodation" for place in places))
        self.assertFalse(any("price" in key for place in places for key in place))

    def test_one_kind_of_accommodation(self):
        self.assertEqual([place["name"] for place in DummyPlaces().search("accommodation", LISBON, category="hostel")],
                         ["Beispiel-Hostel"])
        # For restaurants the kind of accommodation means nothing.
        self.assertEqual(len(DummyPlaces().search("restaurants", LISBON, category="hostel")), 3)

    def test_the_kind_of_accommodation_is_passed_on_to_the_service(self):
        opener = service(200, {"status": "success", "places": [PLACE]})
        PlacesServiceClient("http://places:8000", opener=opener).search("accommodation", LISBON, category="hotel")
        self.assertEqual(opener.calls[0]["body"]["category"], "hotel")
        PlacesServiceClient("http://places:8000", opener=opener).search("accommodation", LISBON)
        self.assertNotIn("category", opener.calls[1]["body"])

    def test_cuisine_and_limit(self):
        self.assertEqual([place["name"] for place in DummyPlaces().search("restaurants", LISBON, cuisine="italian")],
                         ["Trattoria Beispiel"])
        self.assertEqual(len(DummyPlaces().search("restaurants", LISBON, limit=2)), 2)


class PlacesServiceTests(SimpleTestCase):
    @override_settings(PLACES_PROVIDER="places-service", PLACES_SERVICE_USE_CLOUD_RUN_IAM=True)
    def test_cloud_run_uses_the_places_audience(self):
        origin = "https://traveller-places-service-95404614849.europe-west1.run.app"
        answer = BytesIO(json.dumps({"status": "success", "places": [PLACE]}).encode())
        answer.status = 200
        with override_settings(PLACES_SERVICE_URL=origin), patch(
            "planner.providers.place_search.urllib.request.urlopen",
            side_effect=[BytesIO(b"places-test-token"), answer],
        ) as opener:
            self.assertEqual(get_places().search("sights", LISBON), [PLACE])
        identity, search = (call.args[0] for call in opener.call_args_list)
        self.assertEqual(parse_qs(urlsplit(identity.full_url).query), {"audience": [origin]})
        self.assertEqual(search.unredirected_hdrs.get("Authorization"), "Bearer places-test-token")

    def test_asks_the_service_and_returns_its_places(self):
        opener = service(200, {"status": "success", "places": [PLACE], "errors": []})
        places = PlacesServiceClient("http://places:8000/", opener=opener).search(
            "sights", LISBON, limit=4, cuisine=None
        )
        self.assertEqual(places, [PLACE])
        call = opener.calls[0]
        self.assertEqual(call["url"], "http://places:8000/api/v1/place-searches/")
        self.assertEqual(call["body"], {
            "kind": "sights", "center": LISBON, "limit": 4, "language": "de", "cuisine": None,
        })

    def test_a_partial_answer_is_still_shown(self):
        opener = service(200, {"status": "partial", "places": [PLACE], "errors": [{"source": "wikipedia"}]})
        self.assertEqual(PlacesServiceClient("http://places:8000", opener=opener).search("sights", LISBON), [PLACE])

    def test_nothing_found_is_an_empty_list(self):
        opener = service(200, {"status": "no_results", "places": [], "errors": []})
        self.assertEqual(PlacesServiceClient("http://places:8000", opener=opener).search("restaurants", LISBON), [])

    def test_no_usable_answer_is_a_provider_error(self):
        for status, body in ((None, None), (500, None), (200, []), (200, {"status": "success"}),
                             (200, {"status": "unavailable", "places": []}), (400, {"status": "invalid_request"})):
            with self.subTest(status=status, body=body), self.assertRaises(ProviderError):
                with self.assertLogs("planner.providers.place_search", level="WARNING") if not (
                    isinstance(body, dict) and body.get("status") == "unavailable"
                ) else self.assertNoLogs("planner.providers.place_search", level="WARNING"):
                    PlacesServiceClient("http://places:8000", opener=service(status, body)).search("sights", LISBON)


class EndpointTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()

    def post(self, **body):
        return self.client.post("/place-search", {"center": LISBON, **body}, format="json")

    def test_sights(self):
        response = self.post(kind="sights", limit=2)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body["status"], body["error"]), ("ok", None))
        self.assertEqual([place["name"] for place in body["places"]], ["Beispiel-Burg", "Beispiel-Museum"])

    def test_accommodation(self):
        response = self.client.post("/place-search", {"kind": "accommodation", "center": LISBON}, format="json")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body["status"], body["places"][0]["name"], body["places"][0]["kind"]),
                         ("ok", "Hotel Beispiel", "accommodation"))

    def test_accommodation_of_one_kind(self):
        body = self.client.post(
            "/place-search", {"kind": "accommodation", "center": LISBON, "category": "guest_house"}, format="json"
        ).json()
        self.assertEqual([place["name"] for place in body["places"]], ["Pension Beispiel"])
        response = self.client.post(
            "/place-search", {"kind": "accommodation", "center": LISBON, "category": "tent"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_nothing_found(self):
        body = self.post(kind="restaurants", cuisine="thai").json()
        self.assertEqual((body["status"], body["places"]), ("no_results", []))

    def test_invalid_requests(self):
        for body in ({"kind": "hotels"}, {"kind": "sights", "limit": 0},
                     {"kind": "sights", "center": {"latitude": 120, "longitude": 0}}):
            with self.subTest(body=body):
                self.assertEqual(self.post(**body).status_code, 400)

    def test_a_failing_source_is_reported_not_raised(self):
        with override_settings(PLACES_PROVIDER="places-service", PLACES_SERVICE_URL="http://127.0.0.1:9"), \
                self.assertLogs("planner.providers.place_search", level="WARNING"):
            body = self.post(kind="sights").json()
        self.assertEqual((body["status"], body["places"]), ("error", []))
        self.assertEqual(body["error"]["code"], "provider_unavailable")


class RegistryTests(SimpleTestCase):
    def test_choices(self):
        self.assertIsInstance(get_places(), DummyPlaces)
        with override_settings(PLACES_PROVIDER="places-service"):
            self.assertIsInstance(get_places(), PlacesServiceClient)
