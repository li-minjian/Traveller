import datetime
import unittest

from components.flights import (
    DummyFlightProvider,
    FallbackFlightProvider,
    FlightQuery,
    FlightServiceProvider,
    FlightsUnavailable,
    flight_sources,
    is_demo,
)

DAY = datetime.date(2026, 5, 20)


class QueryTests(unittest.TestCase):
    def test_window_and_travelers_are_checked(self):
        with self.assertRaises(ValueError):
            FlightQuery("Berlin", "Lissabon", DAY, DAY - datetime.timedelta(days=1))
        with self.assertRaises(ValueError):
            FlightQuery("Berlin", "Lissabon", DAY, DAY, travelers=0)

    def test_request_is_one_direction_of_the_search_contract(self):
        request = FlightQuery("Berlin", "Lissabon", DAY, DAY, travelers=2).request()
        self.assertEqual((request["return"], request["modes"], request["travelers"]), (None, ["flight"], 2))


class SelectionTests(unittest.TestCase):
    def test_flight_provider_choices_keep_their_meaning(self):
        self.assertIsInstance(flight_sources("dummy", service_url="http://x", timeout_seconds=1)[0], DummyFlightProvider)
        self.assertIsInstance(flight_sources("flight-service", service_url="http://x", timeout_seconds=1)[0],
                              FlightServiceProvider)
        self.assertIsInstance(flight_sources("auto", service_url="http://x", timeout_seconds=1)[0],
                              FallbackFlightProvider)
        with self.assertRaises(ValueError):
            flight_sources("nonsense", service_url="http://x", timeout_seconds=1)


class DemoAndFallbackTests(unittest.TestCase):
    def test_demo_flights_are_recognisable(self):
        flights = DummyFlightProvider().search(FlightQuery("Berlin", "Lissabon", DAY, DAY).request())
        self.assertTrue(flights)
        self.assertTrue(all(is_demo(flight) for flight in flights))
        self.assertFalse(is_demo({"offers": [{"provider": "travelpayouts"}], "inbound": None}))

    def test_fallback_answers_with_demo_flights_when_the_service_fails(self):
        class Down:
            mode, name = "flight", "flight-service"

            def search(self, request):
                raise FlightsUnavailable("down")

        with self.assertLogs("components.flights.service_client", level="WARNING"):
            flights = FallbackFlightProvider(Down(), DummyFlightProvider()).search(
                FlightQuery("Berlin", "Lissabon", DAY, DAY).request()
            )
        self.assertTrue(flights and all(is_demo(flight) for flight in flights))

    def test_service_client_reports_an_unreachable_service(self):
        provider = FlightServiceProvider("http://flight", opener=lambda url, body, timeout: (None, None))
        with self.assertRaises(FlightsUnavailable):
            provider.search(FlightQuery("Berlin", "Lissabon", DAY, DAY).request())


if __name__ == "__main__":
    unittest.main()
