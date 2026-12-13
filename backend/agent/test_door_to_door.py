"""Tests for the way from door to door: picking a connection, the two
addresses, the ways to and from the airport, and how they are stored.

No LLM and no Journey Planner: the rule-based OfflineLLM reads the messages,
the planner is a stub that answers with the shared contract examples.
"""

import datetime
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, modify_settings, override_settings
from rest_framework.test import APIClient

from agent import door_to_door, texts
from agent.planner_client import PlannerUnavailable
from agent.tests import SENTENCE, StubPlanner, example
from llm.offline import extract
from planning.itinerary import (
    ACCESS,
    EGRESS,
    MAIN,
    RETURN,
    Itinerary,
    load_itinerary,
    local_route,
    save_itinerary,
    shift,
    total_price,
)
from planning.models import Leg, Place, PlanningSession, Route

BERLIN = {"label": "Florastraße 10, 13187 Berlin", "latitude": 52.5672, "longitude": 13.4052}
LISBON = {"label": "Rua Augusta 10, 1100-053 Lisboa", "latitude": 38.7103, "longitude": -9.1369}
FIRST, SECOND = (journey["id"] for journey in example("response_ok.json")["journeys"][:2])


class DoorPlanner(StubPlanner):
    """A planner that also finds addresses and plans ways, and records the calls."""

    def __init__(self, *answers):
        super().__init__(*answers)
        self.geocodes, self.ways = [], []
        self.found = {"Berlin": [dict(BERLIN, source="dummy")], "Lissabon": [dict(LISBON, source="dummy")]}
        self.ways_down = False
        self.walk_minutes = 12

    def geocode(self, query, near=None):
        self.geocodes.append((query, near))
        return [dict(point) for point in self.found.get(near, [])]

    def local_routes(self, origin, destination, *, arrive_by=None, depart_after=None, mode="transit"):
        self.ways.append({
            "origin": origin, "destination": destination,
            "arrive_by": arrive_by, "depart_after": depart_after, "mode": mode,
        })
        if self.ways_down:
            raise PlannerUnavailable("down")

        def way(mode, minutes, lines):
            start = shift(arrive_by, -minutes) if arrive_by else depart_after
            end = arrive_by or shift(depart_after, minutes)
            taxi = mode == "taxi"
            legs = []
            for index, line in enumerate(lines):
                # Equal parts; only the first leg starts at the origin.
                legs.append({
                    "mode": mode, "vehicle": None if taxi else "suburban",
                    "origin": {"name": origin["label"] if index == 0 else "Umstieg",
                               "latitude": origin["latitude"], "longitude": origin["longitude"]},
                    "destination": {
                        "name": destination["label"] if index == len(lines) - 1 else "Umstieg",
                        "latitude": destination["latitude"], "longitude": destination["longitude"],
                    },
                    "departure": shift(start, index * minutes // len(lines)),
                    "arrival": shift(start, (index + 1) * minutes // len(lines)),
                    "line": line, "operator": None, "distance_km": 24.0,
                    "price": {"amount": 61.0, "currency": "EUR", "basis": "trip_total"} if taxi else None,
                    "is_price_estimate": taxi,
                    "geometry": [[origin["latitude"], origin["longitude"]],
                                 [destination["latitude"], destination["longitude"]]],
                })
            return {
                "mode": mode, "transfers": len(lines) - 1, "walk_minutes": 0,
                "legs": legs, "departure": start, "arrival": end, "duration_minutes": minutes,
                "is_estimate": taxi, "source": "estimate" if taxi else "transitous",
            }

        if mode in ("walk", "auto"):
            # A short way of a day: on foot, nothing to choose from.
            walk = way("walk", self.walk_minutes, [None])
            walk["legs"][0]["vehicle"] = None
            walk["walk_minutes"] = self.walk_minutes
            return walk, [walk]
        options = [way("transit", 45, ["S9"]), way("transit", 60, ["M4", "RE8"]), way("taxi", 30, [None])]
        route = next((option for option in options if option["mode"] == mode), None)
        return route or way(mode, 35, [None]), options


@override_settings(LLM_PROVIDER="offline")
class ConversationTests(TestCase):
    """The whole conversation through the chat endpoint, as the browser sends it."""

    def setUp(self):
        self.client = APIClient()
        self.session = PlanningSession.objects.create(title="Trip")
        base = f"/api/v1/planning-sessions/{self.session.id}"
        self.url, self.plan_url = f"{base}/messages/", f"{base}/itinerary/"
        self.planner = DoorPlanner(example("response_ok.json"))
        for target in ("planning.views.PlannerClient",):
            patcher = patch(target, return_value=self.planner)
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

    def search(self):
        reply = self.say(SENTENCE + ", nur Hinflug")
        self.assertEqual(reply["result"]["status"], "ok")
        return reply

    def test_from_the_search_to_the_accommodation(self):
        # 1. The search lists the connections and asks which one to take.
        reply = self.search()
        self.assertTrue(reply["content"].endswith(texts.DOOR_QUESTIONS["selected_option"]))
        self.assertEqual(self.plan()["status"], "empty")

        # 2. The choice: the flight is stored, no new search, next question.
        reply = self.say("Ich nehme die erste")
        self.assertIsNone(reply["result"])
        self.assertEqual(len(self.planner.requests), 1)
        # The flight as a card: the route, then one fact per line.
        self.assertIn(
            "Flug: Flughafen Berlin Brandenburg (BER) → Aeroporto de Lisboa (LIS)\n"
            "   Datum: Donnerstag, 20.05.2027\n"
            "   Zeit: 06:00–13:20 Uhr · 2 Umstiege (Flughafen Zürich, Madrid-Barajas)\n"
            "   Preis: 98,00 € pro Person\n"
            "   Am Flughafen: spätestens 04:00 Uhr\n",
            reply["content"],
        )
        self.assertTrue(reply["content"].endswith(
            "Von wo startest du in Berlin? Nenn mir deine Adresse oder eine Haltestelle, "
            "dann plane ich den Weg zum Flughafen."
        ))
        plan = self.plan()
        self.assertEqual((plan["status"], plan["title"]),
                         ("planned", "Flughafen Berlin Brandenburg → Aeroporto de Lisboa"))
        self.assertEqual(self.kinds(), ["main"])
        self.assertEqual(plan["routes"][0]["journey_id"], FIRST)
        self.assertEqual(len(plan["routes"][0]["legs"]), 3)

        # 3. The address: found near Berlin, way planned for two hours before departure.
        reply = self.say("Ich wohne in der Florastraße 10 in Pankow")
        self.assertEqual(self.planner.geocodes, [("Florastraße 10, Pankow", "Berlin")])
        way = self.planner.ways[0]
        self.assertEqual(way["arrive_by"], "2027-05-20T04:00:00+02:00")
        self.assertEqual(way["destination"]["label"], "Flughafen Berlin Brandenburg")
        self.assertEqual(way["mode"], "transit")
        self.assertIn("Start: Florastraße 10, 13187 Berlin", reply["content"])
        # The ways to choose from, the first one planned, a taxi always among them.
        self.assertIn(
            "Zum Flughafen gibt es diese Möglichkeiten:\n"
            "   1. 03:15–04:00 Uhr · 45 min · ohne Umstieg · S9\n"
            "   2. 03:00–04:00 Uhr · 1 h 00 min · 1 Umstieg · M4, RE8\n"
            "   Taxi: 03:30–04:00 Uhr · 30 min · etwa 61,00 € insgesamt (geschätzt)\n"
            "Ehrlich gesagt würde ich hier ein Taxi nehmen: die Fahrt liegt mitten in der Nacht.\n"
            "Eingeplant ist Möglichkeit 1. Sag „Taxi“ oder zum Beispiel „Variante 2“, wenn du es "
            "anders möchtest.",
            reply["content"],
        )
        self.assertEqual(way["destination"]["code"], "BER")
        self.assertTrue(reply["content"].endswith(
            "Wo übernachtest du in Lissabon? Nenn mir die Adresse oder den Namen deiner Unterkunft, "
            "dann plane ich den Weg vom Flughafen dorthin. Wenn du noch keine hast, schreib "
            "„Unterkunft suchen“ und ich zeige dir Hotels und andere Unterkünfte."
        ))
        self.assertEqual(self.kinds(), ["access", "main"])

        # 4. The accommodation: way from the airport, half an hour after landing.
        reply = self.say("Mein Hotel ist in der Rua Augusta 10 in Lissabon")
        self.assertEqual(self.planner.geocodes[-1], ("Rua Augusta 10, Lissabon", "Lissabon"))
        way = self.planner.ways[1]
        self.assertEqual(way["depart_after"], "2027-05-20T13:50:00+01:00")
        self.assertEqual(way["origin"]["label"], "Aeroporto de Lisboa")
        self.assertIn("Zur Unterkunft gibt es diese Möglichkeiten:\n   1. 13:50–14:35 Uhr · 45 min · "
                      "ohne Umstieg · S9\n", reply["content"])
        # In the afternoon public transport is fine: no advice to take a taxi.
        self.assertNotIn("Ehrlich gesagt", reply["content"].split("Zur Unterkunft")[1])
        self.assertTrue(reply["content"].endswith(texts.PLAN_DONE))

        plan = self.plan()
        self.assertEqual(self.kinds(), ["access", "main", "egress"])
        self.assertEqual(plan["places"]["home"]["label"], BERLIN["label"])
        self.assertEqual(plan["places"]["home"]["address"], "Florastraße 10, Pankow")
        self.assertEqual(plan["places"]["accommodation"]["latitude"], LISBON["latitude"])
        self.assertEqual(plan["airport_buffer_minutes"], 120)
        # Two travellers at 98 € each; public transport has no fares yet.
        self.assertEqual(plan["total_price"], {
            "amount": 196.0, "currency": "EUR", "basis": "trip_total", "is_estimate": False,
            "unpriced": ["access", "egress"],
        })
        access = plan["routes"][0]
        self.assertEqual((access["mode"], access["state"], access["source"], access["is_estimate"]),
                         ("transit", "chosen", "transitous", False))
        self.assertEqual(access["legs"][0]["number"], "S9")
        self.assertEqual((access["transfers"], access["walk_minutes"]), (0, 0))
        self.assertEqual([option["mode"] for option in plan["options"]["access"]],
                         ["transit", "transit", "taxi"])
        self.assertNotIn("contacts", access)
        self.assertEqual(len(access["legs"][0]["geometry"]), 2)
        # Stored as rows, the ways hang on the flight.
        main_row = Route.objects.get(session=self.session, kind="main")
        self.assertEqual(Route.objects.get(session=self.session, kind="access").depends_on, main_row)
        self.assertEqual(Leg.objects.filter(route__session=self.session).count(), 5)
        self.assertEqual(Place.objects.filter(session=self.session).count(), 2)

        # 5. Everything is planned: a further message is answered without planning again.
        reply = self.say("Danke!")
        self.assertEqual(reply["content"], texts.PLAN_DONE_TALK)
        self.assertEqual((len(self.planner.requests), len(self.planner.ways)), (1, 2))

    def test_a_click_on_another_connection_plans_both_ways_again(self):
        self.search()
        self.say("Nummer 1")
        self.say("Florastraße 10")
        self.say("Rua Augusta 10")
        self.assertEqual(self.planner.geocodes, [("Florastraße 10", "Berlin"), ("Rua Augusta 10", "Lissabon")])

        reply = self.say(selected_journey=SECOND)
        self.assertIn("Zeit: 07:05–10:45 Uhr · 1 Umstieg (Flughafen Frankfurt am Main)", reply["content"])
        self.assertIn("Zum Flughafen gibt es diese Möglichkeiten:", reply["content"])
        self.assertIn("Zur Unterkunft gibt es diese Möglichkeiten:", reply["content"])
        self.assertTrue(reply["content"].endswith(texts.PLAN_DONE))
        # New times for both ways, the addresses are not searched again.
        self.assertEqual(self.planner.ways[2]["arrive_by"], "2027-05-20T05:05:00+02:00")
        self.assertEqual(self.planner.ways[3]["depart_after"], "2027-05-20T11:15:00+01:00")
        self.assertEqual(len(self.planner.geocodes), 2)
        plan = self.plan()
        self.assertEqual(plan["routes"][1]["journey_id"], SECOND)
        self.assertTrue(all(route["state"] == "chosen" for route in plan["routes"]))

    def test_a_click_before_any_address_asks_where_the_user_starts(self):
        self.search()
        reply = self.say(selected_journey=FIRST)
        self.assertIn("Flug: Flughafen Berlin Brandenburg (BER)", reply["content"])
        self.assertIn("Von wo startest du in Berlin?", reply["content"])
        self.assertEqual(self.kinds(), ["main"])

    def test_an_unknown_connection_is_rejected(self):
        self.search()
        response = self.client.post(self.url, {"fields": {"selected_journey": "nope"}}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("selected_journey", response.json()["error"]["fields"]["fields"])
        self.assertEqual(self.plan()["status"], "empty")

    def test_a_number_outside_the_list_is_explained(self):
        self.search()
        reply = self.say("Nummer 9")
        self.assertTrue(reply["content"].startswith(
            "Diese Angabe konnte ich nicht übernehmen: Auswahl der Verbindung."
        ))
        self.assertIn(texts.DOOR_QUESTIONS["selected_option"], reply["content"])
        self.assertEqual(self.plan()["status"], "empty")
        self.assertEqual(len(self.planner.requests), 1)

    def test_taxi_replaces_the_way_and_has_an_estimated_price(self):
        self.search()
        self.say("Nummer 1")
        self.say("Florastraße 10")
        reply = self.say("Lieber mit dem Taxi zum Flughafen")
        # The planner offered the taxi already: no second request.
        self.assertEqual(len(self.planner.ways), 1)
        self.assertIn("Weg zum Flughafen (Taxi): 03:30–04:00 Uhr, 30 min, etwa 61,00 € insgesamt "
                      "(geschätzt)", reply["content"])
        self.assertIn("Bestell das Taxi rechtzeitig vor. In Berlin: Taxi Berlin, Tel. 030 20 20 20 "
                      "(taxi-berlin.de).", reply["content"])
        plan = self.plan()
        self.assertEqual(plan["modes"], {
            "access": "taxi", "egress": "transit", "return_access": "transit", "return_egress": "transit",
        })
        self.assertEqual(plan["routes"][0]["price"]["amount"], 61.0)
        self.assertTrue(plan["routes"][0]["is_price_estimate"])
        self.assertEqual(plan["total_price"]["amount"], 257.0)
        self.assertTrue(plan["total_price"]["is_estimate"])
        self.assertEqual(plan["total_price"]["unpriced"], [])
        self.assertEqual(plan["routes"][0]["contacts"][0], {
            "name": "Taxi Berlin", "phone": "030 20 20 20", "url": "https://www.taxi-berlin.de",
            "kind": "local",
        })
        self.assertEqual([contact["name"] for contact in plan["routes"][0]["contacts"][1:]],
                         ["Uber", "Bolt", "FREENOW"])
        # Back to public transport: again without a request to the planner.
        reply = self.say("Doch lieber mit der Bahn zum Flughafen")
        self.assertEqual(len(self.planner.ways), 1)
        self.assertEqual(self.plan()["routes"][0]["legs"][0]["number"], "S9")

    def test_another_of_the_listed_ways_can_be_picked(self):
        self.search()
        self.say("Nummer 1")
        self.say("Florastraße 10")
        reply = self.say("Variante 2")
        self.assertEqual(len(self.planner.ways), 1)
        self.assertIn("Weg zum Flughafen (Bahn und Bus): 03:00–04:00 Uhr, 1 h 00 min\n   03:00 M4 bis "
                      "Umstieg\n   03:30 RE8 bis Flughafen Berlin Brandenburg", reply["content"])
        access = self.plan()["routes"][0]
        self.assertEqual([leg["number"] for leg in access["legs"]], ["M4", "RE8"])
        self.assertEqual(access["transfers"], 1)
        # The flight stays the first connection: "Variante 2" is not a flight.
        self.assertEqual(self.plan()["routes"][1]["journey_id"], FIRST)
        # A number that is not in the list is explained.
        reply = self.say("Variante 7")
        self.assertIn("Auswahl des Wegs zum Flughafen", reply["content"])
        self.assertEqual([leg["number"] for leg in self.plan()["routes"][0]["legs"]], ["M4", "RE8"])

    def test_a_taxi_to_a_city_without_an_entry_gets_the_general_hint(self):
        self.search()
        self.say("Nummer 1")
        self.say("Florastraße 10")
        self.say("Rua Augusta 10")
        reply = self.say("und mit dem Taxi zum Hotel")
        self.assertIn("Weg zur Unterkunft (Taxi)", reply["content"])
        self.assertIn("zum Beispiel bei einer Taxizentrale vor Ort oder über eine App wie Uber, Bolt "
                      "oder FREENOW (nicht in jeder Stadt verfügbar)", reply["content"])
        egress = self.plan()["routes"][2]
        self.assertEqual({contact["kind"] for contact in egress["contacts"]}, {"app"})

    def test_an_address_that_is_not_found_is_asked_again(self):
        self.search()
        self.say("Nummer 1")
        self.planner.found["Berlin"] = []
        reply = self.say("Qwertzstraße 999")
        self.assertTrue(reply["content"].startswith(
            "Diese Angabe konnte ich nicht übernehmen: Startadresse."
        ))
        self.assertIn("Von wo startest du in Berlin?", reply["content"])
        self.assertIsNone(self.plan()["places"]["home"])
        self.assertEqual(self.planner.ways, [])

    def test_an_address_far_from_the_airport_is_not_used(self):
        self.search()
        self.say("Nummer 1")
        # The address search answered with a street in Munich.
        self.planner.found["Berlin"] = [{"label": "Hauptstraße 1, München", "latitude": 48.14,
                                         "longitude": 11.58, "source": "dummy"}]
        reply = self.say("Hauptstraße 1")
        self.assertIn("Startadresse", reply["content"])
        self.assertIsNone(self.plan()["places"]["home"])
        self.assertEqual(self.planner.ways, [])
        self.assertEqual(self.kinds(), ["main"])

    def test_a_way_that_cannot_be_planned_is_tried_again_with_the_next_message(self):
        self.search()
        self.say("Nummer 1")
        self.planner.ways_down = True
        reply = self.say("Florastraße 10")
        self.assertIn("Start: Florastraße 10, 13187 Berlin", reply["content"])
        self.assertIn("Weg zum Flughafen", reply["content"].splitlines()[0])  # named as not usable
        self.assertEqual(self.kinds(), ["main"])
        self.assertEqual(self.plan()["places"]["home"]["label"], BERLIN["label"])
        self.planner.ways_down = False
        reply = self.say("Rua Augusta 10")
        self.assertEqual(self.kinds(), ["access", "main", "egress"])
        self.assertIn("Zum Flughafen gibt es diese Möglichkeiten:", reply["content"])

    def test_a_new_search_drops_the_choice_but_keeps_the_addresses(self):
        self.search()
        self.say("Nummer 1")
        self.say("Florastraße 10")
        self.say("Rua Augusta 10")
        self.planner.answers = [example("response_ok.json")]
        reply = self.say("Doch lieber für 3 Personen")
        self.assertEqual(reply["result"]["status"], "ok")
        self.assertEqual(self.planner.requests[-1]["travelers"], 3)
        plan = self.plan()
        self.assertEqual((plan["status"], plan["routes"]), ("empty", []))
        self.assertEqual(plan["places"]["home"]["label"], BERLIN["label"])
        # Picking again plans both ways at once, without asking for the addresses.
        reply = self.say("Nummer 2")
        self.assertEqual(self.kinds(), ["access", "main", "egress"])
        self.assertTrue(reply["content"].endswith(texts.PLAN_DONE))
        self.assertEqual(self.plan()["total_price"]["amount"], 357.0)

    def test_another_city_to_start_from_drops_the_address_there(self):
        self.search()
        self.say("Nummer 1")
        self.say("Florastraße 10")
        self.planner.answers = [example("response_ok.json")]
        self.say(origin="Hamburg")
        plan = self.plan()
        self.assertIsNone(plan["places"]["home"])
        self.assertEqual(plan["routes"], [])

    def test_a_round_trip_stores_the_flight_back(self):
        self.planner.answers = [example("response_round_trip.json")]
        self.say("Ich will am 20. Mai mit 2 Leuten von Berlin nach Lissabon und am 27. Mai zurück")
        reply = self.say("die erste")
        self.assertIn(
            "\nRückflug: Aeroporto de Lisboa (LIS) → Flughafen Berlin Brandenburg (BER)\n"
            "   Datum: Donnerstag, 27.05.2027\n"
            "   Zeit: 05:45–15:35 Uhr · 2 Umstiege (Paris Charles de Gaulle, Flughafen Frankfurt am Main)\n",
            reply["content"],
        )
        # Two hours before the flight home too, in the time of the place it leaves from.
        self.assertIn("   Am Flughafen: spätestens 03:45 Uhr", reply["content"].split("Rückflug:")[1])
        self.assertIn("   Am Flughafen: spätestens 04:00 Uhr", reply["content"].split("Rückflug:")[0])
        self.assertEqual(self.kinds(), ["main", "return"])

    @modify_settings(MIDDLEWARE={"append": "django.contrib.sessions.middleware.SessionMiddleware"})
    @override_settings(
        ISOLATE_PLANNING_SESSIONS=True,
        SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
    )
    def test_the_trip_of_another_browser_is_not_shown(self):
        if True:
            self.assertEqual(self.client.get(self.plan_url).status_code, 404)

    def test_an_empty_session_has_an_empty_trip(self):
        self.assertEqual(self.plan(), {
            "status": "empty", "title": None, "places": {"home": None, "accommodation": None},
            "modes": dict.fromkeys(("access", "egress", "return_access", "return_egress"), "transit"),
            "routes": [],
            "options": {"access": [], "egress": [], "return_access": [], "return_egress": []},
            "items": [], "day_ways": {}, "day_ends": {},
            "airport_buffer_minutes": 120, "total_price": None, "way_choices": [],
        })


class ItineraryTests(TestCase):
    """planning/itinerary.py: what is stored comes back unchanged."""

    def build(self) -> Itinerary:
        itinerary = Itinerary()
        self.assertTrue(itinerary.choose_main(example("response_round_trip.json")["journeys"][0]))
        itinerary.set_place("home", "Florastraße 10", dict(BERLIN, source="photon"))
        planner = DoorPlanner()
        answer, options = planner.local_routes(
            BERLIN, {"label": "BER", "latitude": 52.3667, "longitude": 13.5033},
            arrive_by=itinerary.deadline(ACCESS), mode="taxi",
        )
        itinerary.set_route(
            ACCESS, local_route(ACCESS, "taxi", answer),
            [local_route(ACCESS, option["mode"], option) for option in options],
        )
        itinerary.modes[ACCESS] = "taxi"
        return itinerary

    def test_save_and_load(self):
        session = PlanningSession.objects.create(title="Trip")
        itinerary = self.build()
        save_itinerary(session, itinerary)
        loaded = load_itinerary(PlanningSession.objects.get(pk=session.pk))
        self.assertEqual(loaded.to_dict(2), itinerary.to_dict(2))
        # Local times keep their offset: Lisbon is one hour behind Berlin.
        self.assertEqual(loaded.routes[MAIN]["arrival"], "2027-05-20T13:20:00+01:00")
        self.assertEqual(loaded.routes[MAIN]["departure"], "2027-05-20T06:00:00+02:00")
        # Saving twice replaces the rows instead of adding to them.
        save_itinerary(session, loaded)
        self.assertEqual(Route.objects.filter(session=session).count(), 3)

    def test_a_new_flight_marks_the_ways_stale(self):
        itinerary = self.build()
        itinerary.choose_main(example("response_ok.json")["journeys"][1])
        self.assertEqual(itinerary.routes[ACCESS]["state"], "stale")
        # The ways on offer belonged to the old flight times.
        self.assertEqual(itinerary.options, {})
        self.assertNotIn(RETURN, itinerary.routes)
        self.assertTrue(itinerary.needs_planning(ACCESS))
        self.assertFalse(itinerary.needs_planning(EGRESS))  # no accommodation yet
        self.assertEqual(itinerary.deadline(ACCESS), "2027-05-20T05:05:00+02:00")
        # A stale way does not count towards the price.
        self.assertEqual(total_price(list(itinerary.routes.values()), 1)["amount"], 119.0)

    def test_a_connection_without_coordinates_cannot_be_chosen(self):
        journey = example("response_ok.json")["journeys"][0]
        for leg in journey["legs"]:
            leg.pop("origin_stop")
        self.assertFalse(Itinerary().choose_main(journey))

    def test_deleting_the_session_deletes_the_trip(self):
        session = PlanningSession.objects.create(title="Trip")
        save_itinerary(session, self.build())
        session.delete()
        self.assertEqual((Route.objects.count(), Leg.objects.count(), Place.objects.count()), (0, 0, 0))


class ReadingTests(SimpleTestCase):
    """What the rule-based stand-in reads; a real LLM gets the same fields by prompt."""

    def read(self, text, asked=None):
        data = extract(text, today=datetime.date(2026, 11, 15), asked=asked)
        return door_to_door.extras(data), data

    def test_choice(self):
        self.assertEqual(self.read("Ich nehme den ersten")[0], {"selected_option": 1})
        self.assertEqual(self.read("2", "selected_option")[0], {"selected_option": 2})
        self.assertEqual(self.read("die dritte bitte", "selected_option")[0], {"selected_option": 3})
        # "2" answers the question about travellers, not a choice.
        self.assertEqual(self.read("2", "travelers")[0], {})

    def test_addresses(self):
        self.assertEqual(self.read("Ich wohne in der Florastraße 10 in Pankow")[0],
                         {"home_address": "Florastraße 10, Pankow"})
        self.assertEqual(self.read("Pankow", "home_address")[0], {"home_address": "Pankow"})
        self.assertEqual(self.read("Hotel Lisboa, Rua de São Miguel 12", "accommodation_address")[0],
                         {"accommodation_address": "Hotel Lisboa, Rua de São Miguel 12"})

    def test_a_city_to_start_from_is_not_an_address(self):
        extras, data = self.read("Ich starte von Berlin", "origin")
        self.assertEqual((extras, data["origin"]), ({}, "Berlin"))

    def test_trip_data_wins_over_an_asked_address(self):
        extras, data = self.read("doch lieber am 21. Mai", "home_address")
        self.assertEqual((extras, data["departure_earliest"]), ({}, "2027-05-21"))
        self.assertEqual(self.read("ja", "home_address")[0], {})

    def test_means_of_transport(self):
        self.assertEqual(self.read("Lieber mit dem Taxi zum Flughafen")[0], {"access_mode": "taxi"})
        self.assertEqual(self.read("mit dem Taxi", "accommodation_address")[0], {"egress_mode": "taxi"})
        # What the sentence says wins over the question that is open.
        self.assertEqual(self.read("Lieber mit dem Taxi zum Flughafen", "accommodation_address")[0],
                         {"access_mode": "taxi"})
        self.assertEqual(self.read("und mit dem Taxi zum Hotel", "home_address")[0],
                         {"egress_mode": "taxi"})
        self.assertEqual(
            self.read("Alexanderplatz 1, 10178 Berlin und ich nehme ein Taxi", "home_address")[0],
            {"home_address": "Alexanderplatz 1, 10178 Berlin", "access_mode": "taxi"},
        )

    def test_one_of_the_listed_ways(self):
        self.assertEqual(self.read("Variante 2", "accommodation_address")[0], {"access_option": 2})
        self.assertEqual(self.read("Ich nehme Möglichkeit 3 zum Hotel")[0], {"egress_option": 3})

    def test_values_outside_the_schema_are_ignored(self):
        self.assertEqual(door_to_door.extras({
            "selected_option": True, "home_address": "  ", "accommodation_address": 5,
            "access_mode": "bike", "egress_mode": "car", "access_option": "2", "egress_option": False,
        }), {})
