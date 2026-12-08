"""POST /trip: a flight option of /plan from door to door (planner/trip.py)."""

import datetime

from django.test import SimpleTestCase
from rest_framework.test import APIClient

from components.cities import terminal

HOME = {"latitude": 52.5716, "longitude": 13.4113, "label": "Florastraße 10, Berlin"}
STAY = {"latitude": 38.7105, "longitude": -9.1365, "label": "Rua Augusta 10, Lissabon"}
ORDER = ["access", "outbound", "egress", "stay", "return_access", "inbound", "return_egress"]


def minutes(first: str, second: str) -> float:
    return (datetime.datetime.fromisoformat(second) - datetime.datetime.fromisoformat(first)).total_seconds() / 60


class TripTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        answer = self.client.post("/plan", {
            "origin": "Berlin", "destination": "Lissabon", "travelers": 2,
            "departure": {"earliest": "2027-05-20", "latest": "2027-05-20"},
            "return": {"earliest": "2027-05-24", "latest": "2027-05-24"},
            "max_price": None, "max_stops": None, "modes": ["flight"],
        }, format="json").json()
        self.assertEqual(answer["status"], "ok")
        self.pair = answer["journeys"][0]

    def trip(self, **body):
        response = self.client.post("/trip", {"journey": self.pair, "travelers": 2, **body}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["trip"]

    def test_round_trip_from_door_to_door(self):
        trip = self.trip(home=HOME, stay=STAY)
        self.assertEqual(trip["status"], "complete")
        self.assertEqual([part["kind"] for part in trip["parts"]], ORDER)
        parts = {part["kind"]: part for part in trip["parts"]}
        # At the airport two hours before departure, off it half an hour after landing.
        self.assertGreaterEqual(minutes(parts["access"]["route"]["arrival"], parts["outbound"]["flight"]["departure"]), 120)
        self.assertGreaterEqual(minutes(parts["outbound"]["flight"]["arrival"], parts["egress"]["route"]["departure"]), 30)
        # The way ends at the terminal, not in the middle of the airfield.
        end = parts["access"]["route"]["legs"][-1]["destination"]
        self.assertEqual((end["latitude"], end["longitude"]), terminal("BER"))
        self.assertEqual(parts["stay"]["nights"], 4)
        # Without a timetable every way is an estimate; the flights are demo data.
        self.assertEqual(trip["flags"]["estimates"], ["access", "egress", "return_access", "return_egress"])
        self.assertEqual(trip["flags"]["demo_data"], ["outbound", "inbound"])
        self.assertEqual((trip["departure"], trip["arrival"]),
                         (parts["access"]["route"]["departure"], parts["return_egress"]["route"]["arrival"]))

    def test_costs_add_up_what_is_known_and_name_the_rest(self):
        trip = self.trip(home=HOME, stay=STAY, budget={"amount": 5000, "currency": "EUR"})
        flights = sum(part["price"]["amount"] for part in trip["parts"] if part["kind"] in ("outbound", "inbound"))
        per_person = self.pair["price"]["amount"] + self.pair["inbound"]["price"]["amount"]
        self.assertAlmostEqual(flights, per_person * 2, places=2)
        # Public transport has no fare here, the stay no price: the budget check cannot say "within".
        self.assertIn("stay", trip["costs"]["unpriced"])
        self.assertEqual(trip["budget"]["status"], "unknown")

    def test_taxi_and_a_known_room_price_make_the_budget_check_complete(self):
        ways = dict.fromkeys(("access", "egress", "return_access", "return_egress"), "taxi")
        trip = self.trip(home=HOME, stay=STAY, ways=ways, stay_price={"amount": 90, "currency": "EUR"},
                         budget={"amount": 5000, "currency": "EUR"})
        self.assertEqual(trip["costs"]["unpriced"], [])
        stay = next(part for part in trip["parts"] if part["kind"] == "stay")
        self.assertEqual(stay["price"], {"amount": 360.0, "currency": "EUR"})
        self.assertEqual(trip["budget"]["status"], "within")
        self.assertGreater(trip["costs"]["estimated_share"], 0)
        tight = self.trip(home=HOME, stay=STAY, ways=ways, stay_price={"amount": 90, "currency": "EUR"},
                          budget={"amount": 100, "currency": "EUR"})
        self.assertEqual(tight["budget"]["status"], "over")

    def test_what_is_not_known_is_missing_not_invented(self):
        trip = self.trip(stay=STAY)
        self.assertEqual(trip["status"], "incomplete")
        self.assertEqual([(item["kind"], item["reason"]) for item in trip["missing"]],
                         [("access", "no_home"), ("return_egress", "no_home")])
        one_way = self.client.post("/trip", {"journey": {**self.pair, "inbound": None}}, format="json").json()["trip"]
        self.assertEqual([item["kind"] for item in one_way["missing"]], ["access", "egress", "stay"])

    def test_invalid_input(self):
        self.assertEqual(self.client.post("/trip", {"journey": {"legs": []}}, format="json").status_code, 400)
        no_coordinates = {**self.pair, "inbound": None,
                          "legs": [{**self.pair["legs"][0], "origin_stop": None}]}
        response = self.client.post("/trip", {"journey": no_coordinates, "home": HOME}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post("/trip", {"journey": self.pair, "ways": {"lunch": "taxi"}},
                                          format="json").status_code, 400)
