"""Tests for the provider that asks the Flight Service. No network: the HTTP
call is replaced by a function that returns a recorded answer."""

import json
from io import BytesIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from planner.providers import ProviderError, get_providers
from planner.providers.dummy_flights import DummyFlightProvider
from planner.providers.flight_service import FallbackFlightProvider, FlightServiceProvider
from planner.service import plan
from planner.tests import validated

# What the Flight Service answers for Berlin -> London (shape of
# domain-services/contract/openapi.yaml, values shortened).
ANSWER = {
    "contract_version": "1.0",
    "service_id": "flight",
    "status": "success",
    "journeys": [{
        "id": "travelpayouts-ber-lhr-2027-05-20t10-00-ba992",
        "provider_id": "travelpayouts",
        "legs": [{
            "mode": "flight",
            "origin": {
                "location_id": "berlin", "name": "Berlin Brandenburg Airport", "code": "BER",
                "coordinates": {"latitude": 52.3667, "longitude": 13.5033},
            },
            "destination": {
                "location_id": "london", "name": "London Heathrow Airport", "code": "LHR",
                "coordinates": {"latitude": 51.4706, "longitude": -0.4619},
            },
            "departure_at": "2027-05-20T10:00:00+02:00",
            "arrival_at": "2027-05-20T10:50:00+01:00",
            "operator": "BA",
            "service_number": "BA 992",
            "is_on_demand": False,
        }],
        "offers": [{
            "id": "travelpayouts-ber-lhr-2027-05-20t10-00-ba992-0",
            "provider_id": "travelpayouts",
            "price": {"amount": 119, "currency": "EUR", "basis": "per_person"},
            "price_upper": None,
            "availability": "unknown",
            "is_price_estimate": True,
            "fare_name": None,
            "booking_url": "https://www.aviasales.com/search/BER2005LON1",
        }],
    }],
    "errors": [],
    "retrieved_at": "2027-05-01T09:30:00Z",
}
UNAVAILABLE = {
    "contract_version": "1.0",
    "service_id": "flight",
    "status": "unavailable",
    "journeys": [],
    "errors": [{
        "code": "rate_limited", "message": "BER-LHR: Travelpayouts rate limit reached.",
        "provider_id": "travelpayouts", "field": None, "is_retryable": True,
    }],
    "retrieved_at": "2027-05-01T09:30:00Z",
}


class Recorder:
    """Stands in for the HTTP call and remembers what was sent."""

    def __init__(self, status=200, answer=ANSWER):
        self.status, self.answer, self.calls = status, answer, []

    def __call__(self, url, body, timeout):
        self.calls.append({"url": url, "body": body, "timeout": timeout})
        return self.status, self.answer


def provider(recorder) -> FlightServiceProvider:
    return FlightServiceProvider("http://flight-service:8000/", 5.0, opener=recorder)


def to_london(**changes) -> dict:
    return validated(destination="London", **changes)


class RequestTests(SimpleTestCase):
    def test_sends_coordinates_window_and_passengers(self):
        recorder = Recorder()
        provider(recorder).search(to_london())
        call = recorder.calls[0]
        self.assertEqual(call["url"], "http://flight-service:8000/api/v1/journey-searches/")
        self.assertEqual(call["timeout"], 5.0)
        body = call["body"]
        self.assertEqual(body["origin_id"], "berlin")
        self.assertEqual(body["destination_id"], "london")
        self.assertEqual(body["origin_coordinates"], {"latitude": 52.52, "longitude": 13.4})
        self.assertEqual(body["destination_coordinates"], {"latitude": 51.51, "longitude": -0.13})
        self.assertEqual(body["departure_after"], "2027-05-20T00:00:00+02:00")
        self.assertEqual(body["departure_before"], "2027-05-20T23:59:00+02:00")
        self.assertEqual(len(body["passengers"]), 2)

    def test_unknown_place_is_not_sent(self):
        recorder = Recorder()
        self.assertEqual(provider(recorder).search(validated(destination="Atlantis")), [])
        self.assertEqual(recorder.calls, [])


class AnswerTests(SimpleTestCase):
    def test_journey_keeps_city_names_and_adds_the_airports(self):
        journey = provider(Recorder()).search(to_london())[0]
        leg = journey["legs"][0]
        self.assertEqual((leg["origin"], leg["destination"]), ("Berlin", "London"))
        self.assertEqual(leg["mode"], "flight")
        self.assertEqual(leg["carrier"], "BA")
        self.assertEqual(leg["number"], "BA 992")
        self.assertEqual(leg["departure"], "2027-05-20T10:00:00+02:00")
        self.assertEqual(leg["origin_stop"], {
            "name": "Berlin Brandenburg Airport", "code": "BER",
            "coordinates": {"latitude": 52.3667, "longitude": 13.5033},
        })
        self.assertEqual(leg["destination_stop"]["code"], "LHR")

    def test_offer_carries_price_estimate_flag_and_booking_link(self):
        offer = provider(Recorder()).search(to_london())[0]["offers"][0]
        self.assertEqual(offer["provider"], "travelpayouts")
        self.assertEqual(offer["price"], {"amount": 119.0, "currency": "EUR", "basis": "per_person"})
        self.assertTrue(offer["is_price_estimate"])
        self.assertEqual(offer["booking_url"], "https://www.aviasales.com/search/BER2005LON1")

    def test_planner_ranks_the_flights_like_any_other(self):
        result = plan(to_london(), [provider(Recorder())])
        self.assertEqual(result["status"], "ok")
        journey = result["journeys"][0]
        self.assertEqual(journey["stops"], 0)
        self.assertEqual(journey["duration_minutes"], 110)
        self.assertEqual(journey["total_price"]["amount"], 119.0)

    def test_no_results_is_an_empty_list(self):
        empty = {**ANSWER, "status": "no_results", "journeys": []}
        self.assertEqual(provider(Recorder(answer=empty)).search(to_london()), [])


class FailureTests(SimpleTestCase):
    def test_unavailable_service_raises(self):
        with self.assertRaises(ProviderError) as raised:
            provider(Recorder(answer=UNAVAILABLE)).search(to_london())
        self.assertIn("rate_limited", str(raised.exception))

    def test_no_answer_and_broken_answer_raise(self):
        for status, answer in ((None, None), (503, None), (200, {"status": "success"})):
            with self.subTest(status=status), self.assertRaises(ProviderError):
                provider(Recorder(status, answer)).search(to_london())

    def test_fallback_answers_with_sample_flights(self):
        fallback = FallbackFlightProvider(provider(Recorder(None, None)), DummyFlightProvider())
        with self.assertLogs("planner.providers.flight_service", level="WARNING"):
            journeys = fallback.search(validated())
        self.assertTrue(journeys)
        self.assertEqual({offer["provider"] for journey in journeys for offer in journey["offers"]}, {"dummy"})

    def test_fallback_keeps_an_empty_answer(self):
        empty = {**ANSWER, "status": "no_results", "journeys": []}
        fallback = FallbackFlightProvider(provider(Recorder(answer=empty)), DummyFlightProvider())
        self.assertEqual(fallback.search(to_london()), [])


class RegistryTests(SimpleTestCase):
    def test_choices(self):
        cases = {"dummy": DummyFlightProvider, "flight-service": FlightServiceProvider, "auto": FallbackFlightProvider}
        for choice, expected in cases.items():
            with self.subTest(choice=choice), override_settings(FLIGHT_PROVIDER=choice):
                self.assertIsInstance(get_providers()[0], expected)

    @override_settings(FLIGHT_PROVIDER="nonsense")
    def test_unknown_choice_is_an_error(self):
        with self.assertRaises(ImproperlyConfigured):
            get_providers()


class FlightIamTests(SimpleTestCase):
    origin = "https://traveller-flight-service-95404614849.europe-west1.run.app"

    @override_settings(FLIGHT_PROVIDER="flight-service", FLIGHT_SERVICE_USE_CLOUD_RUN_IAM=True)
    def test_planner_sends_a_token_for_the_canonical_origin(self):
        response = BytesIO(json.dumps(ANSWER).encode())
        response.status = 200
        with override_settings(FLIGHT_SERVICE_URL=self.origin), patch(
            "planner.providers.flight_service.urllib.request.urlopen",
            side_effect=[BytesIO(b"short-lived-test-token"), response],
        ) as opener:
            result = get_providers()[0].search(to_london())
        self.assertEqual(len(result), 1)
        metadata, service = (call.args[0] for call in opener.call_args_list)
        identity = urlsplit(metadata.full_url)
        self.assertEqual(identity.hostname, "metadata.google.internal")
        self.assertEqual(parse_qs(identity.query), {"audience": [self.origin]})
        self.assertEqual(metadata.get_header("Metadata-flavor"), "Google")
        self.assertEqual(service.full_url, self.origin + "/api/v1/journey-searches/")
        self.assertEqual(service.unredirected_hdrs.get("Authorization"), "Bearer short-lived-test-token")

    def test_metadata_failure_does_not_send_an_anonymous_request(self):
        with patch("planner.providers.flight_service.urllib.request.urlopen", side_effect=TimeoutError) as opener:
            with self.assertRaises(ProviderError):
                FlightServiceProvider(self.origin, use_cloud_run_iam=True).search(to_london())
        self.assertEqual(opener.call_count, 1)

    def test_cloud_identity_requires_a_run_https_origin(self):
        for origin in ("http://service.run.app", self.origin + "/api", "https://example.com"):
            with self.subTest(origin=origin), self.assertRaises(ImproperlyConfigured):
                FlightServiceProvider(origin, use_cloud_run_iam=True)


class SampleFlightStopTests(SimpleTestCase):
    def test_sample_flights_carry_airports_with_coordinates(self):
        leg = DummyFlightProvider().search(validated())[0]["legs"][0]
        self.assertEqual(leg["origin_stop"]["code"], "BER")
        self.assertEqual(set(leg["origin_stop"]["coordinates"]), {"latitude", "longitude"})

    def test_every_place_has_an_airport(self):
        from planner.providers.dummy_flights import PLACES
        from planner.providers.hubs import AIRPORTS

        self.assertEqual(set(AIRPORTS), set(PLACES))
