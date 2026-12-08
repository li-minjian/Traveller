import datetime
import unittest

from components.geo import Point
from components.taxi import METHOD, FormulaTaxi, TaxiQuery
from components.testing import BERLIN_TZ

HOME = Point(52.5216, 13.4113, "Alexanderplatz 1")
AIRPORT = Point(52.3667, 13.5033, "Flughafen BER")
DEADLINE = datetime.datetime(2026, 12, 13, 9, 20, tzinfo=BERLIN_TZ)


class TaxiTests(unittest.TestCase):
    def test_formula_price_and_time_always_marked_as_estimate(self):
        estimate = FormulaTaxi().estimate(TaxiQuery(HOME, AIRPORT, arrive_by=DEADLINE))
        # 18.3 km straight line x 1.3 = 23.8 km road; 4.30 + 2.40 x 23.8 = 61.4 -> 61 EUR.
        self.assertEqual(estimate.distance_km, 23.8)
        self.assertEqual(estimate.price, {"amount": 61.0, "currency": "EUR", "basis": "trip_total"})
        # 23.8 km at 45 km/h = 31.7 min + 6 min, rounded up to 40.
        self.assertEqual(estimate.duration_minutes, 40)
        self.assertTrue(estimate.is_estimate)
        self.assertEqual(estimate.method, METHOD)
        route = estimate.route
        self.assertEqual((route["mode"], route["source"], route["is_estimate"]), ("taxi", "estimate", True))
        self.assertTrue(route["legs"][0]["is_price_estimate"])
        self.assertEqual((route["departure"], route["arrival"]), ("2026-12-13T08:40:00+01:00", "2026-12-13T09:20:00+01:00"))

    def test_depart_after_counts_forward_and_short_rides_take_five_minutes(self):
        nearby = Point(52.5220, 13.4120, "Nebenan")
        estimate = FormulaTaxi().estimate(TaxiQuery(HOME, nearby, depart_after=DEADLINE))
        self.assertEqual(estimate.duration_minutes, 10)
        self.assertEqual(estimate.route["departure"], DEADLINE.isoformat())
        self.assertEqual(estimate.to_dict()["is_estimate"], True)

    def test_exactly_one_time(self):
        with self.assertRaises(ValueError):
            TaxiQuery(HOME, AIRPORT)


if __name__ == "__main__":
    unittest.main()
