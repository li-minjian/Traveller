"""Tests for the days of the stay: appointments, lists of sights and restaurants, picks.

No LLM and no Journey Planner: the rule-based OfflineLLM reads the messages,
the planner is a stub with fixed places.
"""

import datetime
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from agent import day_plan, texts
from agent.planner_client import PlannerUnavailable
from agent.test_door_to_door import LISBON, DoorPlanner
from agent.tests import example
from llm.offline import extract
from planning.itinerary import Itinerary, load_itinerary, save_itinerary
from planning.models import DayItem, PlanningSession

ROUND_TRIP = "Ich will am 20. Mai mit 2 Leuten von Berlin nach Lissabon und am 27. Mai zurück"
RESTAURANTS = [
    {"id": "osm-N1", "kind": "restaurant", "name": "Aqui há Peixe", "category": "restaurant",
     "coordinates": {"latitude": 38.7120, "longitude": -9.1420}, "distance_m": 450,
     "cuisine": ["seafood"], "opening_hours": "Tu-Sa 12:00-22:30", "website": "https://example.org/peixe",
     "sources": ["openstreetmap"]},
    {"id": "osm-N2", "kind": "restaurant", "name": "la vita e bella", "category": "restaurant",
     "coordinates": {"latitude": 38.7110, "longitude": -9.1380}, "distance_m": 1200,
     "cuisine": ["italian", "pizza"], "sources": ["openstreetmap"]},
]
SIGHTS = [
    {"id": "osm-W102", "kind": "sight", "name": "Castelo de São Jorge", "category": "attraction",
     "coordinates": {"latitude": 38.7139, "longitude": -9.1335}, "distance_m": 500,
     "opening_hours": "Mo-Su 09:00-21:00", "fee": True, "charge": "15 EUR", "popularity": 30,
     "description": "Das Castelo de São Jorge ist eine Festungsanlage.", "sources": ["openstreetmap", "wikidata"]},
    {"id": "osm-N3", "kind": "sight", "name": "Miradouro de Santa Luzia", "category": "viewpoint",
     "coordinates": {"latitude": 38.7117, "longitude": -9.1303}, "distance_m": 700, "fee": False,
     "popularity": 8, "sources": ["openstreetmap", "wikidata"]},
]


class DayPlanner(DoorPlanner):
    """The planner of the door-to-door tests, which also knows places."""

    def __init__(self, *answers):
        super().__init__(*answers)
        self.place_searches = []
        self.places = {"restaurants": RESTAURANTS, "sights": SIGHTS}
        self.places_down = False
        self.found["Lissabon"] = [dict(LISBON, source="dummy")]

    def geocode(self, query, near=None):
        # A city asked for without "near" is found by its own name.
        self.geocodes.append((query, near))
        return [dict(point) for point in self.found.get(near or query, [])]

    def place_search(self, kind, center, *, limit=6, cuisine=None, category=None):
        self.place_searches.append({
            "kind": kind, "center": center, "limit": limit, "cuisine": cuisine, "category": category,
        })
        if self.places_down:
            raise PlannerUnavailable("down")
        return [dict(place) for place in self.places[kind]]


@override_settings(LLM_PROVIDER="offline")
class DayPlanConversationTests(TestCase):
    """The conversation through the chat endpoint, after a connection is chosen."""

    def setUp(self):
        self.client = APIClient()
        self.session = PlanningSession.objects.create(title="Trip")
        base = f"/api/v1/planning-sessions/{self.session.id}"
        self.url, self.plan_url = f"{base}/messages/", f"{base}/itinerary/"
        self.planner = DayPlanner(example("response_round_trip.json"))
        patcher = patch("planning.views.PlannerClient", return_value=self.planner)
        patcher.start()
        self.addCleanup(patcher.stop)
        quiet = patch("llm.base.logger")
        quiet.start()
        self.addCleanup(quiet.stop)
        # A round trip from 20.05. to 27.05.2027, first connection chosen.
        self.say(ROUND_TRIP)
        self.say("die erste")

    def post(self, text=None, **fields):
        body = {"text": text} if text else {}
        if fields:
            body["fields"] = fields
        return self.client.post(self.url, body, format="json")

    def say(self, text=None, **fields):
        response = self.post(text, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["reply"]

    def items(self):
        return self.client.get(self.plan_url).json()["items"]

    def test_an_appointment_then_restaurants_after_it_then_a_pick(self):
        # 1. The user's own plan for a day, with a place the address search finds.
        reply = self.say("Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum")
        self.assertIn("Eingetragen: Samstag, 22.05., 10:00–18:00 Uhr · Konferenz (Kongresszentrum)", reply["content"])
        self.assertIsNone(reply["suggestions"])
        self.assertEqual(self.planner.geocodes[-1], ("Kongresszentrum", "Lissabon"))
        [appointment] = self.items()
        self.assertEqual((appointment["kind"], appointment["date"], appointment["start"], appointment["end"]),
                         ("appointment", "2027-05-22", "10:00", "18:00"))
        self.assertEqual(appointment["place"]["coordinates"],
                         {"latitude": LISBON["latitude"], "longitude": LISBON["longitude"]})
        # No new flight search: a date in such a message is a day of the stay.
        self.assertEqual(len(self.planner.requests), 1)

        # 2. Restaurants for that day: searched near the appointment, listed by code.
        reply = self.say("Welche Restaurants gibt es am 22.05.2027?")
        search = self.planner.place_searches[-1]
        self.assertEqual((search["kind"], search["center"]["label"]), ("restaurants", "Kongresszentrum"))
        self.assertIn(
            "Restaurants am Samstag, 22.05., in der Nähe von Kongresszentrum:\n"
            "1. Aqui há Peixe · seafood · 450 m · Tu-Sa 12:00-22:30\n"
            "2. la vita e bella · italian, pizza · 1,2 km",
            reply["content"],
        )
        self.assertTrue(reply["content"].endswith(texts.PLACE_LIST_CLOSING["restaurants"]))
        self.assertEqual((reply["suggestions"]["kind"], reply["suggestions"]["date"]), ("restaurants", "2027-05-22"))
        self.assertEqual([place["id"] for place in reply["suggestions"]["places"]], ["osm-N1", "osm-N2"])
        self.assertEqual(len(self.items()), 1)  # a list is not a plan yet

        # 3. A bare number picks from the list just shown, not a flight.
        reply = self.say("Nummer 1 um 19 Uhr")
        self.assertIn("Eingetragen: Samstag, 22.05., 19:00–20:30 Uhr · Aqui há Peixe", reply["content"])
        appointment, dinner = self.items()
        self.assertEqual((dinner["kind"], dinner["title"], dinner["start"], dinner["end"]),
                         ("restaurant", "Aqui há Peixe", "19:00", "20:30"))
        self.assertEqual(dinner["place"]["website"], "https://example.org/peixe")
        self.assertEqual(self.client.get(self.plan_url).json()["routes"][0]["kind"], "main")
        self.assertEqual(DayItem.objects.filter(session=self.session).count(), 2)

    def test_an_appointment_and_the_wish_for_a_restaurant_in_one_message(self):
        reply = self.say(
            "Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum, "
            "danach würde ich gern in ein Restaurant"
        )
        self.assertIn("Eingetragen: Samstag, 22.05., 10:00–18:00 Uhr · Konferenz", reply["content"])
        self.assertIn("Restaurants am Samstag, 22.05.", reply["content"])
        # "Danach": the list is for the time after the appointment.
        self.assertEqual(reply["suggestions"]["time"], "18:00")
        reply = self.say("das zweite")
        self.assertIn("Eingetragen: Samstag, 22.05., 18:00–19:30 Uhr · la vita e bella", reply["content"])

    def test_sights_are_searched_near_the_accommodation_and_added_by_click(self):
        self.say("Florastraße 10")
        self.say("Rua Augusta 10")
        reply = self.say("Was kann ich mir am 23.05.2027 ansehen?")
        self.assertEqual(self.planner.place_searches[-1]["center"]["label"], "Rua Augusta 10, 1100-053 Lisboa")
        self.assertIn("Sehenswürdigkeiten am Sonntag, 23.05., in der Nähe von Rua Augusta 10, 1100-053 Lisboa:\n"
                      "1. Castelo de São Jorge · Sehenswürdigkeit · 500 m · Mo-Su 09:00-21:00 · Eintritt 15 EUR\n"
                      "2. Miradouro de Santa Luzia · Aussichtspunkt · 700 m · Eintritt frei", reply["content"])
        # A click on the card: no time yet, so the agent asks for one.
        reply = self.say(picked_place="osm-N3")
        self.assertIn("Eingetragen: Sonntag, 23.05. · Miradouro de Santa Luzia (noch ohne Uhrzeit)", reply["content"])
        self.assertTrue(reply["content"].endswith(texts.day_ask_time("Miradouro de Santa Luzia")))
        [item] = self.items()
        self.assertEqual((item["kind"], item["start"], item["place"]["id"]), ("sight", None, "osm-N3"))
        # The same place again, now with a time: one entry, not two.
        self.say(picked_place="osm-N3")
        self.assertEqual(len(self.items()), 1)

    def test_without_a_day_the_first_day_there_is_taken_and_named(self):
        reply = self.say("Welche Restaurants gibt es?")
        self.assertIn("Restaurants am Donnerstag, 20.05., in der Nähe von", reply["content"])
        # No accommodation and no entry yet: the centre of the destination.
        self.assertEqual(self.planner.geocodes[-1], ("Lissabon", None))

    def test_a_place_the_user_names_is_looked_up(self):
        self.say("Gibt es italienische Restaurants in der Nähe von Belém?")
        self.assertEqual(self.planner.geocodes[-1], ("Belém", "Lissabon"))
        self.assertEqual(self.planner.place_searches[-1]["cuisine"], "italian")

    def test_what_cannot_be_done_is_explained(self):
        # A day outside the stay.
        reply = self.say("Am 30.05.2027 habe ich von 10 bis 12 Uhr eine Führung")
        self.assertTrue(reply["content"].startswith("Diese Angabe konnte ich nicht übernehmen: Tag."))
        self.assertEqual(self.items(), [])
        # A number without a list.
        self.planner.places["restaurants"] = []
        reply = self.say("Welche Restaurants gibt es am 22.05.2027?")
        self.assertIn("Vorschläge", reply["content"])
        self.assertIsNone(reply["suggestions"])
        # The search for places is down.
        self.planner.places_down = True
        reply = self.say("Was kann ich mir am 23.05.2027 ansehen?")
        self.assertIn("Vorschläge", reply["content"])
        # A place that is not in the last list.
        response = self.post(picked_place="osm-N1")
        self.assertEqual(response.status_code, 400)
        self.assertIn("picked_place", response.json()["error"]["fields"]["fields"])

    def test_a_number_out_of_the_list_is_explained(self):
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        reply = self.say("Nummer 7")
        self.assertIn("Auswahl aus der Liste", reply["content"])
        self.assertEqual(self.items(), [])

    def test_another_destination_drops_the_day_plans(self):
        self.say("Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz")
        self.assertEqual(len(self.items()), 1)
        self.planner.answers = [example("response_round_trip.json")]
        self.say(destination="Madrid")
        self.assertEqual(self.items(), [])


class NoConnectionTests(TestCase):
    def test_days_are_planned_only_after_a_connection_is_chosen(self):
        step = day_plan.advance(Itinerary(), {"suggest_kind": "sights"}, state=None, planner=None)
        self.assertEqual(list(step.problems), ["day_plan"])
        self.assertIsNone(day_plan.advance(Itinerary(), {}, state=None, planner=None))


class StorageTests(TestCase):
    def test_items_come_back_in_order(self):
        session = PlanningSession.objects.create(title="Trip")
        itinerary = Itinerary()
        itinerary.add_item({"date": "2027-05-22", "start": None, "end": None, "kind": "sight",
                            "title": "Ohne Uhrzeit", "place": {"id": "a", "name": "Ohne Uhrzeit"}})
        itinerary.add_item({"date": "2027-05-22", "start": "19:00", "end": "20:30", "kind": "restaurant",
                            "title": "Abendessen", "place": {"id": "b", "name": "Abendessen"}})
        itinerary.add_item({"date": "2027-05-21", "start": "10:00", "end": None, "kind": "appointment",
                            "title": "Termin", "place": {}})
        save_itinerary(session, itinerary)
        loaded = load_itinerary(PlanningSession.objects.get(pk=session.pk))
        self.assertEqual([item["title"] for item in loaded.items], ["Termin", "Abendessen", "Ohne Uhrzeit"])
        self.assertEqual(loaded.items, itinerary.items)
        self.assertEqual(loaded.to_dict()["items"], itinerary.items)


class ReadingTests(SimpleTestCase):
    """What the rule-based stand-in reads; a real LLM gets the same fields by prompt."""

    def read(self, text, asked=None):
        data = extract(text, today=datetime.date(2026, 11, 15), asked=asked)
        return day_plan.extras(data), data

    def test_appointment(self):
        extras, data = self.read("Am 14.12. habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum")
        self.assertEqual(extras, {"plan_date": "2026-12-14", "plan_time": "10:00", "plan_end": "18:00",
                                  "appointment": "Konferenz", "appointment_place": "Kongresszentrum"})
        # Not a new travel date.
        self.assertIsNone(data["departure_earliest"])

    def test_wishes(self):
        self.assertEqual(self.read("Welche Restaurants gibt es am 14.12. in der Nähe vom Hotel?")[0],
                         {"suggest_kind": "restaurants", "plan_date": "2026-12-14", "suggest_near": "Hotel"})
        self.assertEqual(self.read("Was kann ich mir am 15.12. ansehen?")[0],
                         {"suggest_kind": "sights", "plan_date": "2026-12-15"})
        extras, data = self.read("Gibt es italienische Restaurants in der Nähe von Belém?")
        self.assertEqual((extras["suggest_cuisine"], extras["suggest_near"], data["origin"]), ("italian", "Belém", None))

    def test_a_number_picks_a_place_only_when_a_list_was_shown(self):
        extras, data = self.read("Nummer 2 um 19 Uhr", "picked_place")
        self.assertEqual((extras, data["selected_option"]), ({"plan_time": "19:00", "picked_place": 2}, None))
        self.assertEqual(self.read("Ich nehme Nummer 3", "picked_place")[0], {"picked_place": 3})
        # Without a list the number means a flight connection.
        extras, data = self.read("Ich nehme Nummer 2")
        self.assertEqual((extras, data["selected_option"]), ({}, 2))

    def test_trip_data_stays_trip_data(self):
        extras, data = self.read("doch lieber am 21. Mai fliegen", "picked_place")
        self.assertEqual((extras, data["departure_earliest"]), ({}, "2027-05-21"))

    def test_values_outside_the_schema_are_ignored(self):
        self.assertEqual(day_plan.extras({
            "suggest_kind": "hotels", "plan_date": "morgen", "plan_time": "25:00", "plan_end": 18,
            "suggest_near": " ", "picked_place": True, "appointment": None,
        }), {})
        self.assertEqual(day_plan.extras({"plan_time": "9:05"}), {"plan_time": "09:05"})
