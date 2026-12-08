"""The components over HTTP (planner/component_views.py): ok, no_results, unavailable, 400."""

from unittest import mock

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient

from components.flights import FlightsUnavailable
from components.geocoding import GeocodingUnavailable
from components.places import PlacesUnavailable
from components.transit import TransitAnswer, TransitUnavailable

HOME = {"latitude": 52.5216, "longitude": 13.4113, "label": "Alexanderplatz 1"}
AIRPORT = {"latitude": 52.3667, "longitude": 13.5033, "label": "Flughafen BER", "code": "BER"}
LISBON = {"latitude": 38.7139, "longitude": -9.1334}
ARRIVE = "2026-12-13T09:20:00+01:00"


class Failing:
    """A source that cannot be reached."""

    name = "failing"

    def __init__(self, error):
        self._error = error

    def __getattr__(self, method):
        def fail(*args, **kwargs):
            raise self._error("down")
        return fail


class Timetable:
    name = "fake-timetable"

    def __init__(self, answer):
        self._answer = answer
        self.queries = []

    def search(self, query):
        self.queries.append(query)
        return self._answer


class ComponentEndpointTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()

    def post(self, path, body):
        return self.client.post(path, body, format="json")

    def test_overview_names_every_component_and_its_source(self):
        body = self.client.get("/components").json()
        sources = {item["name"]: item["source"] for item in body["components"]}
        self.assertEqual(sources, {"geocoding": "dummy", "transit": None, "taxi": "estimate",
                                   "places": "dummy", "flights": ["dummy"]})

    def test_geocoding(self):
        body = self.post("/components/geocoding", {"query": "Florastraße 10, Berlin"}).json()
        self.assertEqual((body["status"], body["source"]), ("ok", "dummy"))
        self.assertEqual(set(body["results"][0]), {"label", "latitude", "longitude", "source"})
        self.assertEqual(self.post("/components/geocoding", {"query": "Hauptstraße 1"}).json()["status"], "no_results")
        self.assertEqual(self.post("/components/geocoding", {}).status_code, 400)

    def test_geocoding_unavailable_is_not_no_results(self):
        with mock.patch("planner.component_views.get_geocoder", return_value=Failing(GeocodingUnavailable)):
            body = self.post("/components/geocoding", {"query": "Florastraße 10, Berlin"}).json()
        self.assertEqual((body["status"], body["error"]["code"]), ("unavailable", "provider_unavailable"))

    def test_taxi_is_always_an_estimate(self):
        body = self.post("/components/taxi", {"origin": HOME, "destination": AIRPORT, "arrive_by": ARRIVE}).json()
        self.assertEqual(body["status"], "ok")
        estimate = body["estimate"]
        self.assertTrue(estimate["is_estimate"])
        self.assertEqual(estimate["route"]["mode"], "taxi")
        self.assertEqual(estimate["route"]["arrival"], ARRIVE)
        self.assertIn("Schätzung", estimate["method"])

    def test_taxi_needs_exactly_one_time(self):
        self.assertEqual(self.post("/components/taxi", {"origin": HOME, "destination": AIRPORT}).status_code, 400)

    def test_transit_without_a_timetable_says_so(self):
        body = self.post("/components/transit", {"origin": HOME, "destination": AIRPORT, "arrive_by": ARRIVE}).json()
        self.assertEqual((body["status"], body["error"]["code"]), ("unavailable", "not_configured"))

    @override_settings(LOCAL_ROUTES="transitous")
    def test_transit_answers_with_the_timetable_and_the_requested_offset(self):
        ride = {"mode": "transit", "legs": [], "source": "transitous", "is_estimate": False}
        timetable = Timetable(TransitAnswer(connections=(ride,), walk=None, source="transitous"))
        with mock.patch("planner.component_views.get_transit", return_value=timetable):
            body = self.post("/components/transit",
                             {"origin": HOME, "destination": AIRPORT, "arrive_by": ARRIVE}).json()
        self.assertEqual((body["status"], body["connections"]), ("ok", [ride]))
        self.assertEqual(timetable.queries[0].arrive_by.isoformat(), ARRIVE)
        empty = Timetable(TransitAnswer(connections=(), walk=None, source="transitous"))
        with mock.patch("planner.component_views.get_transit", return_value=empty):
            body = self.post("/components/transit", {"origin": HOME, "destination": AIRPORT, "arrive_by": ARRIVE})
        self.assertEqual(body.json()["status"], "no_results")
        with mock.patch("planner.component_views.get_transit", return_value=Failing(TransitUnavailable)):
            body = self.post("/components/transit", {"origin": HOME, "destination": AIRPORT, "arrive_by": ARRIVE})
        self.assertEqual(body.json()["status"], "unavailable")

    def test_places(self):
        body = self.post("/components/places", {"kind": "accommodation", "center": LISBON, "min_stars": 3}).json()
        self.assertEqual((body["status"], body["source"]), ("ok", "dummy"))
        self.assertEqual([place["name"] for place in body["places"]], ["Hotel Beispiel"])
        self.assertEqual(self.post("/components/places", {"kind": "castles", "center": LISBON}).status_code, 400)
        self.assertEqual(self.post("/components/places", {"kind": "sights", "center": LISBON,
                                                          "min_stars": 6}).status_code, 400)

    def test_places_unavailable(self):
        with mock.patch("planner.component_views.get_places", return_value=Failing(PlacesUnavailable)):
            body = self.post("/components/places", {"kind": "sights", "center": LISBON}).json()
        self.assertEqual((body["status"], body["places"]), ("unavailable", []))

    def test_flights_mark_demo_data(self):
        body = self.post("/components/flights", {
            "origin": "Berlin", "destination": "Lissabon",
            "departure": {"earliest": "2026-05-20", "latest": "2026-05-20"},
        }).json()
        self.assertEqual((body["status"], body["sources"], body["demo_data"]), ("ok", ["dummy"], True))
        self.assertTrue(body["flights"])
        self.assertEqual(body["flights"][0]["offers"][0]["provider"], "dummy")

    def test_flights_unavailable_and_invalid_window(self):
        with mock.patch("planner.component_views.get_providers", return_value=[Failing(FlightsUnavailable)]):
            body = self.post("/components/flights", {
                "origin": "Berlin", "destination": "Lissabon",
                "departure": {"earliest": "2026-05-20", "latest": "2026-05-20"},
            }).json()
        self.assertEqual((body["status"], body["demo_data"]), ("unavailable", False))
        response = self.post("/components/flights", {
            "origin": "Berlin", "destination": "Lissabon",
            "departure": {"earliest": "2026-05-21", "latest": "2026-05-20"},
        })
        self.assertEqual(response.status_code, 400)
