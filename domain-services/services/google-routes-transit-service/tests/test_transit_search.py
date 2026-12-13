import asyncio
import json
import unittest
from datetime import UTC, datetime

from adapters.google_routes import GoogleRoutesAdapter, HttpResponse
from adapters.google_routes.adapter import API_URL, FIELD_MASK, request_body as google_body
from adapters.google_routes.convert import mode_of
from transit_request.request import parse_request
from transit_request.search import TransitSearch, handle_search

from .helpers import CONTRACT, HAS_SCHEMA_TOOLS, assert_matches_openapi, fixture, request_body

KEY = "test-key-123456"


class FakeTransport:
    """Answers every Google call with one response; records the calls."""

    def __init__(self, response=None, delay=0.0):
        self.response = response or HttpResponse(200, fixture("google-transit-berlin.json"))
        self.delay = delay
        self.calls = []

    async def __call__(self, url, body, headers, timeout):
        self.calls.append((url, json.loads(body), dict(headers)))
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.response


def run(transport, body=None, timeout=0.5) -> tuple[int, dict]:
    search = TransitSearch(GoogleRoutesAdapter(KEY, transport=transport), timeout_seconds=timeout)
    return asyncio.run(handle_search(json.dumps(body or request_body()).encode(), search))


class GoogleRequestTests(unittest.TestCase):
    def test_one_transit_call_with_alternatives_and_field_mask(self):
        transport = FakeTransport()
        run(transport)
        self.assertEqual(len(transport.calls), 1)
        url, body, headers = transport.calls[0]
        self.assertEqual(url, API_URL)
        self.assertEqual((headers["X-Goog-Api-Key"], headers["X-Goog-FieldMask"]), (KEY, FIELD_MASK))
        self.assertEqual(body["travelMode"], "TRANSIT")
        self.assertIs(body["computeAlternativeRoutes"], True)
        self.assertEqual(body["polylineQuality"], "HIGH_QUALITY")
        self.assertEqual(body["origin"]["location"]["latLng"], {"latitude": 52.5251, "longitude": 13.3694})

    def test_departure_time_in_utc_and_never_in_the_past(self):
        request = parse_request(request_body())
        before = datetime(2026, 12, 1, tzinfo=UTC)
        self.assertEqual(google_body(request, now=before)["departureTime"], "2026-12-15T07:00:00Z")
        later = datetime(2026, 12, 20, 9, 30, tzinfo=UTC)
        self.assertEqual(google_body(request, now=later)["departureTime"], "2026-12-20T09:30:00Z")

    def test_key_is_not_shown(self):
        self.assertNotIn(KEY, repr(GoogleRoutesAdapter(KEY)))


class ConversionTests(unittest.TestCase):
    def setUp(self):
        status, self.body = run(FakeTransport())
        self.assertEqual(status, 200)
        self.journeys = self.body["journeys"]

    def test_success_without_the_route_on_foot_only(self):
        self.assertEqual((self.body["status"], self.body["service_id"], self.body["contract_version"]), ("success", "transit", "1.1"))
        self.assertEqual(len(self.journeys), 2)

    def test_legs_with_walks_and_transfer(self):
        legs = self.journeys[0]["legs"]
        self.assertEqual([leg["mode"] for leg in legs], ["walk", "train", "walk", "train", "walk"])
        s5, u6 = legs[1], legs[3]
        self.assertEqual((s5["service_number"], s5["operator"]), ("S5", "S-Bahn Berlin GmbH"))
        self.assertEqual((u6["service_number"], u6["operator"]), ("U6", "BVG"))
        self.assertEqual((s5["origin"]["name"], s5["destination"]["name"]), ("S+U Berlin Hauptbahnhof", "S+U Friedrichstraße"))
        self.assertTrue(all(not leg["is_on_demand"] for leg in legs))

    def test_times_in_the_offset_of_the_request(self):
        legs = self.journeys[0]["legs"]
        walk, s5, transfer, u6, last = legs
        self.assertEqual((s5["departure_at"], s5["arrival_at"]), ("2026-12-15T08:08:00+01:00", "2026-12-15T08:12:00+01:00"))
        # 5 minutes on foot, arriving when the S5 departs
        self.assertEqual((walk["departure_at"], walk["arrival_at"]), ("2026-12-15T08:03:00+01:00", "2026-12-15T08:08:00+01:00"))
        self.assertEqual((transfer["departure_at"], transfer["arrival_at"]), ("2026-12-15T08:12:00+01:00", "2026-12-15T08:16:00+01:00"))
        self.assertEqual((last["departure_at"], last["arrival_at"]), ("2026-12-15T08:22:00+01:00", "2026-12-15T08:27:00+01:00"))

    def test_location_ids_only_at_both_ends(self):
        stops = [stop for leg in self.journeys[0]["legs"] for stop in (leg["origin"], leg["destination"])]
        self.assertEqual(stops[0]["location_id"], "berlin")
        self.assertEqual(stops[-1]["location_id"], "berlin")
        self.assertTrue(all(stop["location_id"] is None for stop in stops[1:-1]))
        self.assertEqual(stops[0]["coordinates"], {"latitude": 52.5251, "longitude": 13.3694})

    def test_geometry_of_every_leg(self):
        walk, s5 = self.journeys[0]["legs"][:2]
        # Two WALK steps form one leg; the shared point is not repeated.
        self.assertEqual(walk["geometry"], [[52.5251, 13.3694], [52.5253, 13.3699], [52.5249, 13.3696]])
        self.assertEqual(s5["geometry"][0], [52.5249, 13.3696])
        self.assertEqual(s5["geometry"][-1], [52.5202, 13.387])
        self.assertTrue(all(len(leg["geometry"]) >= 2 for j in self.journeys for leg in j["legs"]))

    def test_fare_as_estimate_and_null_without_fare(self):
        offers = self.journeys[0]["offers"]
        self.assertEqual(offers[0]["price"], {"amount": 3.8, "currency": "EUR", "basis": "per_person"})
        self.assertEqual((offers[0]["is_price_estimate"], offers[0]["availability"]), (True, "unknown"))
        self.assertIsNone(self.journeys[1]["offers"])
        self.assertEqual([leg["mode"] for leg in self.journeys[1]["legs"]], ["walk", "bus", "walk"])

    def test_ids_are_unique(self):
        ids = [journey["id"] for journey in self.journeys]
        self.assertEqual(len(ids), len(set(ids)))

    def test_departure_before_drops_later_journeys(self):
        _, body = run(FakeTransport(), request_body(departure_before="2026-12-15T08:05:00+01:00"))
        self.assertEqual(len(body["journeys"]), 1)
        self.assertEqual(body["journeys"][0]["legs"][1]["service_number"], "S5")

    @unittest.skipUnless(HAS_SCHEMA_TOOLS, "jsonschema/pyyaml not installed")
    def test_answer_matches_openapi(self):
        assert_matches_openapi(self.body, "JourneySearchResult")


class VehicleTypeTests(unittest.TestCase):
    def test_trams_and_subways_are_trains(self):
        for vehicle, mode in {"SUBWAY": "train", "TRAM": "train", "HIGH_SPEED_TRAIN": "train", "BUS": "bus",
                              "TROLLEYBUS": "bus", "FERRY": "ferry", "CABLE_CAR": "bus", None: "bus"}.items():
            with self.subTest(vehicle=vehicle):
                self.assertEqual(mode_of(vehicle), mode)


class StatusTests(unittest.TestCase):
    def test_no_route_is_no_results(self):
        _, body = run(FakeTransport(HttpResponse(200, fixture("google-no-route.json"))))
        self.assertEqual((body["status"], body["journeys"], body["errors"]), ("no_results", [], []))

    def test_provider_errors_are_unavailable(self):
        cases = [
            (HttpResponse(400, fixture("google-error-api-key.json")), "authentication_failed"),
            (HttpResponse(403, b"{}"), "authentication_failed"),
            (HttpResponse(429, b"{}"), "rate_limited"),
            (HttpResponse(503, b""), "provider_unavailable"),
            (HttpResponse(400, b'{"error": {"message": "Invalid departure time."}}'), "invalid_provider_response"),
            (HttpResponse(200, b"not json"), "invalid_provider_response"),
            (HttpResponse(200, b'{"routes": [{"legs": [{"steps": [{"travelMode": "TRANSIT"}]}]}]}'), "invalid_provider_response"),
        ]
        for response, code in cases:
            with self.subTest(code=code, status=response.status):
                _, body = run(FakeTransport(response))
                self.assertEqual(body["status"], "unavailable")
                self.assertEqual((body["errors"][0]["code"], body["errors"][0]["provider_id"]), (code, "google-routes"))
                self.assertNotIn(KEY, json.dumps(body))

    def test_timeout(self):
        _, body = run(FakeTransport(delay=0.2), timeout=0.05)
        self.assertEqual((body["status"], body["errors"][0]["code"], body["errors"][0]["is_retryable"]), ("unavailable", "timeout", True))

    def test_invalid_requests_are_400(self):
        status, body = run(FakeTransport(), {"origin_coordinates": {"latitude": 52.5, "longitude": 13.4}})
        self.assertEqual(status, 400)
        self.assertIn("destination_coordinates", body["error"]["fields"])
        search = TransitSearch(GoogleRoutesAdapter(KEY, transport=FakeTransport()))
        status, body = asyncio.run(handle_search(b"{not json", search))
        self.assertEqual((status, body["error"]["code"]), (400, "parse_error"))

    def test_contract_example_request(self):
        example = json.loads((CONTRACT / "examples" / "request.json").read_text(encoding="utf-8"))
        status, body = run(FakeTransport(), example)
        self.assertEqual(status, 200)
        if HAS_SCHEMA_TOOLS:
            assert_matches_openapi(body, "JourneySearchResult")
