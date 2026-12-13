"""Tests for the way back of a round trip: from the accommodation to the
airport in time for the flight home, and from the home airport back home.

No LLM and no Journey Planner: the rule-based OfflineLLM reads the messages,
the planner is the stub of the door-to-door tests.
"""

from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from agent import door_to_door, texts
from agent.test_door_to_door import BERLIN, LISBON, DoorPlanner
from agent.tests import SENTENCE, example
from llm.offline import extract
from planning.itinerary import (
    ACCESS,
    EGRESS,
    KINDS,
    MAIN,
    RETURN,
    RETURN_ACCESS,
    RETURN_EGRESS,
    WAYS,
    Itinerary,
    load_itinerary,
    local_route,
    save_itinerary,
    ways_of,
)
from planning.models import PlanningSession, Route

ROUND_TRIP = "Ich will am 20. Mai mit 2 Leuten von Berlin nach Lissabon und am 27. Mai zurück"
HOME = "Ich wohne in der Florastraße 10 in Pankow"
HOTEL = "Mein Hotel ist in der Rua Augusta 10 in Lissabon"


@override_settings(LLM_PROVIDER="offline")
class ReturnWayConversationTests(TestCase):
    """The whole conversation through the chat endpoint, as the browser sends it."""

    def setUp(self):
        self.client = APIClient()
        self.session = PlanningSession.objects.create(title="Trip")
        base = f"/api/v1/planning-sessions/{self.session.id}"
        self.url, self.plan_url = f"{base}/messages/", f"{base}/itinerary/"
        self.planner = DoorPlanner(example("response_round_trip.json"))
        patcher = patch("planning.views.PlannerClient", return_value=self.planner)
        patcher.start()
        self.addCleanup(patcher.stop)
        quiet = patch("llm.base.logger")
        quiet.start()
        self.addCleanup(quiet.stop)

    def say(self, text=None, **fields):
        body = {"text": text} if text else {}
        if fields:
            body["fields"] = fields
        response = self.client.post(self.url, body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["reply"]

    def plan(self):
        return self.client.get(self.plan_url).json()

    def kinds(self):
        return [route["kind"] for route in self.plan()["routes"]]

    def way(self, origin=None, destination=None):
        """The request to the planner for the way with this start or this end."""
        return next(
            way for way in self.planner.ways
            if (origin is None or way["origin"]["label"] == origin)
            and (destination is None or way["destination"]["label"] == destination)
        )

    def start(self):
        self.say(ROUND_TRIP)
        self.say("die erste")

    def test_the_home_address_gives_the_way_there_and_the_way_back_home(self):
        self.start()
        self.assertEqual(self.kinds(), ["main", "return"])
        reply = self.say(HOME)
        # Two ways hang on the home address: to the airport, and from it after the flight back.
        self.assertEqual(len(self.planner.ways), 2)
        out = self.way(destination="Flughafen Berlin Brandenburg")
        self.assertEqual((out["arrive_by"], out["depart_after"]), ("2027-05-20T04:00:00+02:00", None))
        back = self.way(origin="Flughafen Berlin Brandenburg")
        # Half an hour after the flight home lands at 15:35.
        self.assertEqual((back["depart_after"], back["arrive_by"]), ("2027-05-27T16:05:00+02:00", None))
        self.assertEqual((back["origin"]["code"], back["destination"]["label"]), ("BER", BERLIN["label"]))
        self.assertEqual(self.kinds(), ["access", "main", "return", "return_egress"])

        content = reply["content"]
        self.assertIn("Zum Flughafen gibt es diese Möglichkeiten:\n   1. 03:15–04:00 Uhr · 45 min", content)
        self.assertIn(
            "Für den Rückweg nach Hause am 27.05. gibt es diese Möglichkeiten:\n"
            "   1. 16:05–16:50 Uhr · 45 min · ohne Umstieg · S9\n"
            "   2. 16:05–17:05 Uhr · 1 h 00 min · 1 Umstieg · M4, RE8\n"
            "   Taxi: 16:05–16:35 Uhr · 30 min · etwa 61,00 € insgesamt (geschätzt)\n"
            "Eingeplant ist Möglichkeit 1. Sag „Taxi für den Rückweg nach Hause“ oder zum Beispiel "
            "„Variante 2 für den Rückweg nach Hause“, wenn du es anders möchtest.",
            content,
        )
        # In the afternoon public transport is fine: the advice belongs to the night ride only.
        self.assertEqual(content.count("Ehrlich gesagt"), 1)
        self.assertLess(content.index("Zum Flughafen gibt es"), content.index("Für den Rückweg nach Hause"))
        self.assertTrue(content.endswith(texts.DOOR_QUESTIONS["accommodation_address"].format(
            origin="Berlin", destination="Lissabon")))

    def test_the_accommodation_gives_the_way_there_and_the_way_back_to_the_airport(self):
        self.start()
        self.say(HOME)
        reply = self.say(HOTEL)
        self.assertEqual(len(self.planner.ways), 4)
        there = self.way(origin="Aeroporto de Lisboa")
        self.assertEqual(there["depart_after"], "2027-05-20T13:50:00+01:00")
        back = self.way(destination="Aeroporto de Lisboa")
        # Two hours before the flight home leaves at 05:45, in Lisbon time.
        self.assertEqual((back["arrive_by"], back["origin"]["label"]), ("2027-05-27T03:45:00+01:00", LISBON["label"]))
        self.assertEqual(back["destination"]["code"], "LIS")
        self.assertEqual(self.kinds(), list(KINDS))

        content = reply["content"]
        self.assertIn(
            "Für den Rückweg zum Flughafen am 27.05. gibt es diese Möglichkeiten:\n"
            "   1. 03:00–03:45 Uhr · 45 min · ohne Umstieg · S9\n", content,
        )
        # At three in the morning the agent says honestly that a taxi is the better idea.
        back_part = content.split("Für den Rückweg zum Flughafen")[1]
        self.assertIn("Ehrlich gesagt würde ich hier ein Taxi nehmen: die Fahrt liegt mitten in der Nacht.", back_part)
        self.assertIn("Sag „Taxi für den Rückweg zum Flughafen“", back_part)
        self.assertTrue(content.endswith(texts.PLAN_DONE))

        plan = self.plan()
        self.assertEqual(sorted(plan["options"]), ["access", "egress", "return_access", "return_egress"])
        self.assertEqual([option["mode"] for option in plan["options"]["return_access"]],
                         ["transit", "transit", "taxi"])
        # Both flights have a price; public transport has no fares.
        self.assertEqual(plan["total_price"]["unpriced"], ["access", "egress", "return_access", "return_egress"])
        # Stored as rows: each way hangs on its own flight.
        rows = {row.kind: row for row in Route.objects.filter(session=self.session)}
        self.assertEqual(rows["access"].depends_on, rows["main"])
        self.assertEqual(rows["egress"].depends_on, rows["main"])
        self.assertEqual(rows["return_access"].depends_on, rows["return"])
        self.assertEqual(rows["return_egress"].depends_on, rows["return"])

        # Everything is planned: a further message plans nothing again.
        self.say("Danke!")
        self.assertEqual(len(self.planner.ways), 4)

    def test_both_addresses_in_one_go_report_the_ways_in_the_order_of_the_addresses(self):
        self.start()
        self.say(HOME)
        content = self.say(HOTEL)["content"]
        self.assertLess(content.index("Unterkunft: "), content.index("Zur Unterkunft gibt es"))
        self.assertLess(content.index("Zur Unterkunft gibt es"), content.index("Für den Rückweg zum Flughafen"))

    def test_a_taxi_for_the_way_back_to_the_airport(self):
        self.start()
        self.say(HOME)
        self.say(HOTEL)
        reply = self.say("Taxi für den Rückweg zum Flughafen")
        # The planner offered the taxi already: no further request.
        self.assertEqual(len(self.planner.ways), 4)
        self.assertIn("Rückweg zum Flughafen (Taxi): am 27.05. 03:15–03:45 Uhr, 30 min, etwa 61,00 € insgesamt "
                      "(geschätzt)", reply["content"])
        # The taxi is ordered in Lisbon, a city without an entry: the general hint.
        self.assertIn("Bestell das Taxi rechtzeitig vor, zum Beispiel bei einer Taxizentrale vor Ort", reply["content"])
        self.assertNotIn("Taxi Berlin", reply["content"])
        plan = self.plan()
        self.assertEqual(plan["modes"], {
            "access": "transit", "egress": "transit", "return_access": "taxi", "return_egress": "transit",
        })
        back = next(route for route in plan["routes"] if route["kind"] == "return_access")
        self.assertEqual((back["mode"], back["price"]["amount"]), ("taxi", 61.0))
        self.assertEqual([contact["kind"] for contact in back["contacts"]], ["app", "app", "app"])
        # The other three ways are untouched.
        self.assertEqual(
            [route["mode"] for route in plan["routes"] if route["kind"] in ("access", "egress", "return_egress")],
            ["transit", "transit", "transit"],
        )
        self.assertEqual(plan["total_price"]["unpriced"], ["access", "egress", "return_egress"])

    def test_a_taxi_home_from_the_airport_names_the_berlin_taxi(self):
        self.start()
        self.say(HOME)
        reply = self.say("Vom Flughafen nach Hause lieber mit dem Taxi")
        self.assertIn("Rückweg nach Hause (Taxi): am 27.05. 16:05–16:35 Uhr", reply["content"])
        self.assertIn("In Berlin: Taxi Berlin, Tel. 030 20 20 20", reply["content"])
        self.assertEqual(self.plan()["modes"]["return_egress"], "taxi")
        self.assertEqual(self.plan()["modes"]["access"], "transit")

    def test_another_listed_way_back_can_be_picked(self):
        self.start()
        self.say(HOME)
        reply = self.say("Variante 2 für den Rückweg nach Hause")
        self.assertEqual(len(self.planner.ways), 2)
        self.assertIn("Rückweg nach Hause (Bahn und Bus): am 27.05. 16:05–17:05 Uhr, 1 h 00 min", reply["content"])
        back = next(route for route in self.plan()["routes"] if route["kind"] == "return_egress")
        self.assertEqual([leg["number"] for leg in back["legs"]], ["M4", "RE8"])
        # The way to the airport keeps its first option.
        self.assertEqual(self.plan()["routes"][0]["legs"][0]["number"], "S9")

    def test_a_number_outside_the_list_of_ways_back_is_explained(self):
        self.start()
        self.say(HOME)
        reply = self.say("Variante 7 für den Rückweg nach Hause")
        self.assertIn("Auswahl des Rückwegs nach Hause", reply["content"])
        back = next(route for route in self.plan()["routes"] if route["kind"] == "return_egress")
        self.assertEqual(back["legs"][0]["number"], "S9")

    def test_one_way_has_no_way_back(self):
        self.planner.answers = [example("response_ok.json")]
        self.say(SENTENCE + ", nur Hinflug")
        self.say("die erste")
        self.say(HOME)
        self.say(HOTEL)
        self.assertEqual(self.kinds(), ["access", "main", "egress"])
        self.assertEqual(len(self.planner.ways), 2)

    def test_another_connection_plans_all_four_ways_again(self):
        self.start()
        self.say(HOME)
        self.say(HOTEL)
        second = example("response_round_trip.json")["journeys"][1]
        reply = self.say(selected_journey=second["id"])
        self.assertEqual(len(self.planner.ways), 8)
        self.assertEqual(self.kinds(), list(KINDS))
        self.assertTrue(all(route["state"] == "chosen" for route in self.plan()["routes"]))
        for title in ("Zum Flughafen", "Zur Unterkunft", "Für den Rückweg zum Flughafen", "Für den Rückweg nach Hause"):
            self.assertIn(f"{title}", reply["content"])
        # The ways back follow the times of the new flight home.
        back = second["inbound"]["legs"]
        latest = [way for way in self.planner.ways[4:] if way["destination"]["label"] == back[0]["origin_stop"]["name"]]
        self.assertEqual(len(latest), 1)

    def test_a_way_back_that_cannot_be_planned_is_tried_again(self):
        self.start()
        self.planner.ways_down = True
        reply = self.say(HOME)
        self.assertEqual(self.kinds(), ["main", "return"])
        self.assertIn("Diese Angabe konnte ich nicht übernehmen", reply["content"])
        self.planner.ways_down = False
        self.say("Danke!")
        self.assertEqual(self.kinds(), ["access", "main", "return", "return_egress"])

    def test_another_city_to_fly_to_drops_both_ways_of_the_accommodation(self):
        self.start()
        self.say(HOME)
        self.say(HOTEL)
        self.planner.answers = [example("response_round_trip.json")]
        self.say("Doch lieber nach Madrid")
        plan = self.plan()
        self.assertIsNone(plan["places"]["accommodation"])
        self.assertEqual(plan["routes"], [])
        self.assertIsNotNone(plan["places"]["home"])


class ItineraryReturnTests(TestCase):
    """planning/itinerary.py: the four ways, their flights, their deadlines."""

    def build(self) -> Itinerary:
        itinerary = Itinerary()
        self.assertTrue(itinerary.choose_main(example("response_round_trip.json")["journeys"][0]))
        itinerary.set_place("home", "Florastraße 10", dict(BERLIN, source="photon"))
        itinerary.set_place("accommodation", "Rua Augusta 10", dict(LISBON, source="photon"),
                            info={"name": "Hotel Beispiel", "stars": 4.0})
        return itinerary

    def test_each_way_knows_its_place_its_flight_and_its_direction(self):
        self.assertEqual(WAYS, {
            ACCESS: ("home", MAIN, True), EGRESS: ("accommodation", MAIN, False),
            RETURN_ACCESS: ("accommodation", RETURN, True), RETURN_EGRESS: ("home", RETURN, False),
        })
        self.assertEqual(ways_of("home"), [ACCESS, RETURN_EGRESS])
        self.assertEqual(ways_of("accommodation"), [EGRESS, RETURN_ACCESS])

    def test_airports_and_times_of_the_ways_back(self):
        itinerary = self.build()
        self.assertEqual((itinerary.hub(RETURN_ACCESS)["code"], itinerary.hub(RETURN_EGRESS)["code"]), ("LIS", "BER"))
        self.assertEqual(itinerary.deadline(RETURN_ACCESS), "2027-05-27T03:45:00+01:00")
        self.assertEqual(itinerary.deadline(RETURN_EGRESS), "2027-05-27T16:05:00+02:00")
        self.assertEqual(itinerary.stay(), ("2027-05-20", "2027-05-27"))
        self.assertTrue(all(itinerary.needs_planning(kind) for kind in WAYS))

    def test_one_way_needs_no_way_back(self):
        itinerary = self.build()
        itinerary.choose_main(example("response_ok.json")["journeys"][0])
        self.assertNotIn(RETURN, itinerary.routes)
        self.assertEqual([kind for kind in WAYS if itinerary.needs_planning(kind)], [ACCESS, EGRESS])
        self.assertEqual(itinerary.stay(), ("2027-05-20", None))

    def test_one_way_after_a_round_trip_drops_the_ways_back(self):
        itinerary = self.build()
        planner = DoorPlanner()
        for kind in WAYS:
            answer, options = planner.local_routes(BERLIN, LISBON, arrive_by=itinerary.deadline(kind))
            itinerary.set_route(kind, local_route(kind, "transit", answer), [])
        itinerary.choose_main(example("response_ok.json")["journeys"][0])
        self.assertEqual(sorted(itinerary.routes), ["access", "egress", "main"])
        self.assertEqual({itinerary.routes[kind]["state"] for kind in (ACCESS, EGRESS)}, {"stale"})

    def test_another_accommodation_makes_only_its_two_ways_stale(self):
        itinerary = self.build()
        planner = DoorPlanner()
        for kind in WAYS:
            answer, _ = planner.local_routes(BERLIN, LISBON, arrive_by=itinerary.deadline(kind))
            itinerary.set_route(kind, local_route(kind, "transit", answer), [answer])
        itinerary.day_ways["2027-05-22"] = [{"kind": "day"}]
        itinerary.set_place("accommodation", "Rua Nova 1", dict(LISBON, source="photon"))
        self.assertEqual({kind: itinerary.routes[kind]["state"] for kind in WAYS}, {
            ACCESS: "chosen", EGRESS: "stale", RETURN_ACCESS: "stale", RETURN_EGRESS: "chosen",
        })
        self.assertEqual(sorted(itinerary.options), [ACCESS, RETURN_EGRESS])
        # The days start and end at the accommodation: their ways are gone too.
        self.assertEqual(itinerary.day_ways, {})

    def test_save_and_load_keeps_ways_modes_place_info_and_day_ways(self):
        session = PlanningSession.objects.create(title="Trip")
        itinerary = self.build()
        planner = DoorPlanner()
        for kind in WAYS:
            answer, options = planner.local_routes(BERLIN, LISBON, arrive_by=itinerary.deadline(kind))
            itinerary.set_route(
                kind, local_route(kind, "transit", answer),
                [local_route(kind, option["mode"], option) for option in options],
            )
        itinerary.set_mode(RETURN_ACCESS, "taxi")
        way, _ = planner.local_routes(LISBON, LISBON, arrive_by="2027-05-22T10:00:00+01:00", mode="auto")
        itinerary.day_ways["2027-05-22"] = [{
            **local_route("day", "walk", way), "date": "2027-05-22", "position": 0,
            "from": "Hotel Beispiel", "to": "Castelo", "conflict_minutes": None,
        }]
        save_itinerary(session, itinerary)
        loaded = load_itinerary(PlanningSession.objects.get(pk=session.pk))
        self.assertEqual(loaded.to_dict(2), itinerary.to_dict(2))
        self.assertEqual(loaded.modes[RETURN_ACCESS], "taxi")
        self.assertEqual(loaded.routes[RETURN_ACCESS]["mode"], "taxi")
        self.assertEqual(loaded.places["accommodation"]["info"], {"name": "Hotel Beispiel", "stars": 4.0})
        self.assertEqual(loaded.day_ways["2027-05-22"][0]["to"], "Castelo")
        self.assertEqual([route["kind"] for route in loaded.to_dict()["routes"]], list(KINDS))
        self.assertEqual(Route.objects.filter(session=session).count(), 6)
        # The kind of a way back is longer than the old ten characters.
        self.assertEqual(Route.objects.get(session=session, kind="return_access").mode, "taxi")


class ReturnReadingTests(SimpleTestCase):
    """llm/offline.py and door_to_door.extras: the words for the way back."""

    def read(self, text, asked=None):
        return door_to_door.extras(extract(text, asked=asked))

    def test_means_of_transport_for_the_way_back(self):
        self.assertEqual(self.read("Taxi für den Rückweg zum Flughafen"), {"return_access_mode": "taxi"})
        self.assertEqual(self.read("Für die Rückreise zum Flughafen nehme ich die Bahn"), {"return_access_mode": "transit"})
        self.assertEqual(self.read("Vom Flughafen nach Hause mit dem Taxi"), {"return_egress_mode": "taxi"})
        self.assertEqual(self.read("Nach Hause fahre ich mit dem Auto"), {"return_egress_mode": "car"})

    def test_one_of_the_listed_ways_back(self):
        self.assertEqual(self.read("Variante 2 für den Rückweg zum Flughafen"), {"return_access_option": 2})
        self.assertEqual(self.read("Variante 3 für den Rückweg nach Hause"), {"return_egress_option": 3})

    def test_without_a_word_for_the_way_back_the_way_there_is_meant(self):
        self.assertEqual(self.read("Lieber mit dem Taxi zum Flughafen"), {"access_mode": "taxi"})
        self.assertEqual(self.read("Variante 2"), {"access_option": 2})

    def test_the_way_back_is_no_address_even_when_one_is_asked_for(self):
        for asked in ("home_address", "accommodation_address"):
            with self.subTest(asked=asked):
                self.assertEqual(self.read("Taxi für den Rückweg zum Flughafen", asked=asked),
                                 {"return_access_mode": "taxi"})

    def test_a_car_at_the_destination_is_ignored(self):
        self.assertEqual(self.read("Für den Rückweg zum Flughafen mit dem Auto"), {})
        self.assertEqual(door_to_door.extras({"return_access_mode": "car", "egress_mode": "car"}), {})
        self.assertEqual(door_to_door.extras({"return_egress_mode": "car"}), {"return_egress_mode": "car"})

    def test_values_outside_the_schema_are_ignored(self):
        self.assertEqual(door_to_door.extras({
            "return_access_option": "2", "return_egress_option": True, "return_access_mode": "bike",
        }), {})
