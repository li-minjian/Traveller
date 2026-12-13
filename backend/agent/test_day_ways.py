"""Tests for the ways between the entries of a day, and for the warnings when
an entry cannot work out with the flights.

No LLM and no Journey Planner: the rule-based OfflineLLM reads the messages,
the planner is a stub with fixed places at different points of the city.
"""

from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from agent import day_ways, texts
from agent.planner_client import PlannerUnavailable
from agent.test_day_plan import RESTAURANTS, ROUND_TRIP, SIGHTS, DayPlanner
from agent.test_door_to_door import LISBON
from agent.tests import example
from planning.itinerary import Itinerary
from planning.models import PlanningSession

HOME = "Ich wohne in der Florastraße 10 in Pankow"
HOTEL = "Mein Hotel ist in der Rua Augusta 10 in Lissabon"
CONGRESS = {"label": "Centro de Congressos de Lisboa", "latitude": 38.7008, "longitude": -9.1825}
STAYS = [
    {"id": "osm-N301", "kind": "accommodation", "name": "Hotel do Chiado", "category": "hotel",
     "coordinates": {"latitude": 38.7108, "longitude": -9.1392}, "distance_m": 210, "stars": 4.0,
     "address": "Rua Nova do Almada 114, Lisboa", "website": "https://example.org/chiado",
     "phone": "+351 213 256 100", "sources": ["openstreetmap"]},
    {"id": "osm-N303", "kind": "accommodation", "name": "Lisbon Lounge Hostel", "category": "hostel",
     "coordinates": {"latitude": 38.7105, "longitude": -9.1375}, "distance_m": 480, "stars": None,
     "sources": ["openstreetmap"]},
]


class TripPlanner(DayPlanner):
    """A planner whose places lie at different points, so there are ways between them."""

    def __init__(self, *answers):
        super().__init__(*answers)
        self.spots = {"Kongresszentrum": [dict(CONGRESS, source="dummy")]}
        self.places["accommodation"] = STAYS
        self.short_ways_down = False

    def geocode(self, query, near=None):
        if query in self.spots:
            self.geocodes.append((query, near))
            return [dict(point) for point in self.spots[query]]
        return super().geocode(query, near)

    def local_routes(self, origin, destination, *, arrive_by=None, depart_after=None, mode="transit"):
        if mode == "auto" and self.short_ways_down:
            self.ways.append({"origin": origin, "destination": destination, "arrive_by": arrive_by,
                              "depart_after": depart_after, "mode": mode})
            raise PlannerUnavailable("down")
        return super().local_routes(origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode=mode)

    def short_ways(self):
        """The requests for ways of a day, in the order of the day."""
        asked = [way for way in self.ways if way["mode"] == "auto"]
        return sorted(asked, key=lambda way: way["arrive_by"] or way["depart_after"])


STAY_DAYS = [f"2027-05-{day}" for day in range(20, 28)]


class Conversation(TestCase):
    """A round trip from 20.05. to 27.05.2027 with the first connection chosen."""

    with_hotel = True
    #: The user has said for every day that it starts and ends at the accommodation,
    #: so the ways from and to it are planned. False: nothing is said, as in a new trip.
    days_at_hotel = True

    def setUp(self):
        self.client = APIClient()
        self.session = PlanningSession.objects.create(title="Trip")
        base = f"/api/v1/planning-sessions/{self.session.id}"
        self.url, self.plan_url = f"{base}/messages/", f"{base}/itinerary/"
        self.planner = TripPlanner(example("response_round_trip.json"))
        patcher = patch("planning.views.PlannerClient", return_value=self.planner)
        patcher.start()
        self.addCleanup(patcher.stop)
        quiet = patch("llm.base.logger")
        quiet.start()
        self.addCleanup(quiet.stop)
        self.say(ROUND_TRIP)
        self.say("die erste")
        if self.with_hotel:
            self.say(HOME)
            self.say(HOTEL)
        if self.days_at_hotel:
            self.session.day_ends = {date: {"start": "stay", "end": "stay"} for date in STAY_DAYS}
            self.session.save(update_fields=["day_ends"])

    def post(self, text=None, **fields):
        body = {"text": text} if text else {}
        if fields:
            body["fields"] = fields
        return self.client.post(self.url, body, format="json")

    def say(self, text=None, **fields):
        response = self.post(text, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["reply"]

    def plan(self):
        return self.client.get(self.plan_url).json()

    def items(self):
        return self.plan()["items"]

    def ways(self, date):
        return self.plan()["day_ways"].get(date, [])


@override_settings(LLM_PROVIDER="offline")
class DayWayConversationTests(Conversation):
    def test_hotel_to_appointment_to_restaurant_and_back(self):
        # 1. One entry: the way there in time, and the way back when it ends.
        reply = self.say("Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum")
        first, last = self.planner.short_ways()
        self.assertEqual((first["origin"]["label"], first["destination"]["label"], first["arrive_by"]),
                         ("Unterkunft", "Kongresszentrum", "2027-05-22T10:00:00+01:00"))
        self.assertEqual((last["origin"]["label"], last["destination"]["label"], last["depart_after"]),
                         ("Kongresszentrum", "Unterkunft", "2027-05-22T18:00:00+01:00"))
        self.assertIn(
            "Wege am Samstag, 22.05.: 2 Wege geplant\n"
            "   09:48–10:00 Uhr · Unterkunft → Kongresszentrum · zu Fuß · 12 min\n"
            "   18:00–18:12 Uhr · Kongresszentrum → Unterkunft · zu Fuß · 12 min",
            reply["content"],
        )
        ways = self.ways("2027-05-22")
        self.assertEqual([(way["position"], way["from"], way["to"]) for way in ways],
                         [(0, "Unterkunft", "Kongresszentrum"), (None, "Kongresszentrum", "Unterkunft")])
        self.assertEqual({way["kind"] for way in ways}, {"day"})
        self.assertEqual(ways[0]["legs"][0]["mode"], "walk")
        self.assertEqual(len(ways[0]["legs"][0]["geometry"]), 2)
        # Ways of a day are no routes of the trip and cost nothing.
        self.assertEqual(len(self.plan()["routes"]), 6)
        self.assertEqual(self.plan()["total_price"]["unpriced"], ["access", "egress", "return_access", "return_egress"])

        # 2. A second entry: the chain is planned again, now with three ways.
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        self.planner.ways.clear()
        reply = self.say("Nummer 1 um 19 Uhr")
        asked = self.planner.short_ways()
        self.assertEqual(
            [(way["origin"]["label"], way["destination"]["label"]) for way in asked],
            [("Unterkunft", "Kongresszentrum"), ("Kongresszentrum", "Aqui há Peixe"), ("Aqui há Peixe", "Unterkunft")],
        )
        # In time for the table at 19:00, and home when the meal ends at 20:30.
        self.assertEqual((asked[1]["arrive_by"], asked[2]["depart_after"]),
                         ("2027-05-22T19:00:00+01:00", "2027-05-22T20:30:00+01:00"))
        self.assertIn(
            "Wege am Samstag, 22.05.: 3 Wege geplant\n"
            "   09:48–10:00 Uhr · Unterkunft → Kongresszentrum · zu Fuß · 12 min\n"
            "   18:48–19:00 Uhr · Kongresszentrum → Aqui há Peixe · zu Fuß · 12 min\n"
            "   20:30–20:42 Uhr · Aqui há Peixe → Unterkunft · zu Fuß · 12 min",
            reply["content"],
        )
        self.assertEqual([way["position"] for way in self.ways("2027-05-22")], [0, 1, None])
        self.assertNotIn("Achtung", reply["content"])

        # 3. A message about something else plans nothing again.
        self.planner.ways.clear()
        self.say("Danke!")
        self.assertEqual(self.planner.ways, [])

    def test_a_way_that_starts_before_the_entry_before_ends_is_marked(self):
        self.say("Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum")
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        self.planner.walk_minutes = 25
        reply = self.say("Nummer 1 um 18:15 Uhr")
        self.assertIn(
            "   17:50–18:15 Uhr · Kongresszentrum → Aqui há Peixe · zu Fuß · 25 min\n"
            "   Achtung: Dafür müsstest du schon um 17:50 Uhr los, 10 min bevor der Eintrag davor endet.",
            reply["content"],
        )
        ways = self.ways("2027-05-22")
        self.assertEqual([way["conflict_minutes"] for way in ways], [None, 10, None])
        # The entry is stored all the same: the user decides what gives.
        self.assertEqual([item["title"] for item in self.items()], ["Konferenz", "Aqui há Peixe"])

    def test_an_entry_without_a_time_is_left_out_and_named(self):
        self.say("Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum")
        self.say("Was kann ich mir am 22.05.2027 ansehen?")
        self.planner.ways.clear()
        reply = self.say("Nummer 1")
        self.assertIn("Eingetragen: Samstag, 22.05. · Castelo de São Jorge (noch ohne Uhrzeit)", reply["content"])
        self.assertIn("   Ohne Uhrzeit oder Ort plane ich keinen Weg: Castelo de São Jorge.", reply["content"])
        self.assertIn("Wege am Samstag, 22.05.: 2 Wege geplant", reply["content"])
        self.assertEqual(len(self.planner.short_ways()), 2)
        self.assertTrue(reply["content"].endswith(texts.day_ask_time("Castelo de São Jorge")))

    def test_an_entry_at_the_accommodation_needs_no_way(self):
        # The address search finds "Hotelbar" at the hotel itself.
        self.planner.spots["Hotelbar"] = [dict(LISBON, source="dummy")]
        reply = self.say("Am 22.05.2027 habe ich von 20 bis 21 Uhr ein Treffen in der Hotelbar")
        self.assertIn("Eingetragen: Samstag, 22.05., 20:00–21:00 Uhr · Treffen (Hotelbar)", reply["content"])
        # The answer says why there is no way, instead of leaving a gap.
        self.assertIn(
            "Wege am Samstag, 22.05.: keiner nötig\n   Ohne Weg: „Treffen“ liegt direkt bei deiner Unterkunft.",
            reply["content"],
        )
        self.assertEqual(self.planner.short_ways(), [])
        self.assertEqual(self.ways("2027-05-22"), [])

    def test_a_place_of_the_same_name_in_another_city_is_not_used(self):
        # The address search answers with a café in Braga, 320 km away, before the one in Lisbon.
        braga = {"label": "A Brasileira, Braga", "latitude": 41.5510, "longitude": -8.4229}
        lisbon = {"label": "A Brasileira, Rua Garrett 120, Lisboa", "latitude": 38.7107, "longitude": -9.1421}
        self.planner.spots["Café A Brasileira"] = [braga, lisbon]
        reply = self.say("Am 22.05.2027 habe ich von 9 bis 10 Uhr ein Frühstück im Café A Brasileira")
        [breakfast] = self.items()
        self.assertEqual(breakfast["place"]["coordinates"], {"latitude": 38.7107, "longitude": -9.1421})
        self.assertEqual(breakfast["place"]["address"], lisbon["label"])
        self.assertIn("Wege am Samstag, 22.05.: 2 Wege geplant", reply["content"])

    def test_a_place_that_is_only_found_far_away_gets_no_way(self):
        self.planner.spots["Café A Brasileira"] = [
            {"label": "A Brasileira, Braga", "latitude": 41.5510, "longitude": -8.4229},
        ]
        reply = self.say("Am 22.05.2027 habe ich von 9 bis 10 Uhr ein Frühstück im Café A Brasileira")
        # The appointment is stored, but without a place on the map, and the user is told.
        [breakfast] = self.items()
        self.assertEqual(breakfast["place"], {"name": "Café A Brasileira"})
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Ort des Termins.", reply["content"])
        self.assertIn("Eingetragen: Samstag, 22.05., 09:00–10:00 Uhr · Frühstück (Café A Brasileira)", reply["content"])
        # Nothing to list: the reason is already given above.
        self.assertNotIn("Wege am", reply["content"])
        # No way of several hundred kilometres is asked from the planner.
        self.assertEqual(self.planner.short_ways(), [])
        self.assertEqual(self.ways("2027-05-22"), [])

    def test_a_search_near_a_place_that_is_only_found_far_away_is_refused(self):
        self.planner.spots["Braga"] = [{"label": "Braga", "latitude": 41.5510, "longitude": -8.4229}]
        reply = self.say("Welche Restaurants gibt es in der Nähe von Braga?", selected_day="2027-05-22")
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Ort für die Suche.", reply["content"])
        self.assertIsNone(reply["suggestions"])
        self.assertEqual(self.planner.place_searches, [])

    def test_ways_that_cannot_be_planned_are_tried_again_with_the_next_message(self):
        self.planner.short_ways_down = True
        reply = self.say("Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum")
        # The entry is stored; only the ways are missing, and the user is told.
        self.assertEqual(len(self.items()), 1)
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Wege am Tag.", reply["content"])
        self.assertEqual(self.ways("2027-05-22"), [])
        self.planner.short_ways_down = False
        self.say("Danke!")
        self.assertEqual(len(self.ways("2027-05-22")), 2)

    def test_another_accommodation_plans_the_ways_of_all_days_again(self):
        self.say("Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum")
        self.say("Am 23.05.2027 habe ich von 9 bis 12 Uhr einen Workshop im Kongresszentrum")
        self.planner.ways.clear()
        reply = self.say("Unterkunft suchen")
        self.assertEqual(reply["suggestions"]["kind"], "accommodation")
        self.assertEqual(self.planner.short_ways(), [])
        reply = self.say("Nummer 1")
        self.assertIn("Unterkunft: Hotel do Chiado, Rua Nova do Almada 114, Lisboa", reply["content"])
        self.assertIn(texts.DAY_WAYS_REPLANNED, reply["content"])
        asked = self.planner.short_ways()
        self.assertEqual(len(asked), 4)
        self.assertEqual({way["origin"]["label"] for way in asked if way["arrive_by"]}, {"Hotel do Chiado"})
        starts = {way["origin"]["latitude"] for way in asked if way["arrive_by"]}
        self.assertEqual(starts, {38.7108})
        self.assertEqual(self.ways("2027-05-23")[0]["from"], "Hotel do Chiado")


@override_settings(LLM_PROVIDER="offline")
class WithoutAccommodationTests(Conversation):
    with_hotel = False

    def test_only_the_ways_between_the_entries_are_planned(self):
        reply = self.say("Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum")
        # One entry and no accommodation: nowhere to come from.
        self.assertNotIn("Wege am", reply["content"])
        self.assertEqual(self.planner.short_ways(), [])
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        reply = self.say("Nummer 1 um 19 Uhr")
        self.assertIn(
            "Wege am Samstag, 22.05.: 1 Weg geplant\n"
            "   18:48–19:00 Uhr · Kongresszentrum → Aqui há Peixe · zu Fuß · 12 min\n"
            "   Deine Unterkunft kenne ich noch nicht, deshalb fehlen die Wege von dort und zurück.",
            reply["content"],
        )
        self.assertEqual([way["position"] for way in self.ways("2027-05-22")], [1])


@override_settings(LLM_PROVIDER="offline")
class WarningTests(Conversation):
    """Entries that cannot work out with the flights are stored, with a warning."""

    def test_an_entry_before_the_arrival(self):
        # Landing 13:20, at the accommodation 14:35 (way from the airport).
        reply = self.say("Am 20.05.2027 habe ich von 10 bis 12 Uhr ein Treffen im Kongresszentrum")
        self.assertIn(
            "Eingetragen: Donnerstag, 20.05., 10:00–12:00 Uhr · Treffen (Kongresszentrum)\n"
            "   Achtung: Du bist an dem Tag erst gegen 14:35 Uhr in der Unterkunft. Das liegt davor.",
            reply["content"],
        )
        self.assertEqual(len(self.items()), 1)

    def test_an_entry_after_the_arrival_is_fine(self):
        reply = self.say("Am 20.05.2027 habe ich von 16 bis 18 Uhr ein Treffen im Kongresszentrum")
        self.assertNotIn("Achtung", reply["content"])

    def test_an_entry_after_leaving_for_the_flight_home(self):
        # The flight home leaves at 05:45; the way to the airport starts at 03:00.
        reply = self.say("Am 27.05.2027 habe ich von 9 bis 10 Uhr ein Frühstück im Kongresszentrum")
        self.assertIn(
            "   Achtung: Dein Rückflug geht um 05:45 Uhr, um 03:00 Uhr musst du los zum Flughafen. "
            "Das überschneidet sich.",
            reply["content"],
        )

    def test_a_day_in_between_has_no_warning(self):
        reply = self.say("Am 23.05.2027 habe ich von 6 bis 7 Uhr einen Lauf im Kongresszentrum")
        self.assertNotIn("Achtung", reply["content"])


@override_settings(LLM_PROVIDER="offline")
class WarningWithoutAddressesTests(Conversation):
    with_hotel = False

    def test_without_the_ways_the_flight_times_and_the_buffers_count(self):
        # Half an hour after landing at 13:20.
        reply = self.say("Am 20.05.2027 habe ich von 13 bis 14 Uhr ein Treffen im Kongresszentrum")
        self.assertIn("Achtung: Du bist an dem Tag erst gegen 13:50 Uhr aus dem Flughafen.", reply["content"])
        # Two hours before the flight home at 05:45.
        reply = self.say("Am 27.05.2027 habe ich von 4 bis 5 Uhr ein Treffen im Kongresszentrum")
        self.assertIn("um 03:45 Uhr solltest du am Flughafen sein", reply["content"])


class ChainTests(SimpleTestCase):
    """agent/day_ways.py on an itinerary in memory."""

    def itinerary(self, *, hotel=True, at_hotel=True) -> Itinerary:
        itinerary = Itinerary()
        itinerary.choose_main(example("response_round_trip.json")["journeys"][0])
        if hotel:
            itinerary.set_place("accommodation", "Rua Augusta 10", dict(LISBON, source="dummy"))
        if at_hotel:
            # The user said that these days start and end at the accommodation.
            for date in ("2027-05-22", "2027-05-23"):
                for end in ("start", "end"):
                    itinerary.set_day_end(date, end, "stay")
        return itinerary

    def item(self, title, start, end, latitude, date="2027-05-22"):
        place = {"name": title, "coordinates": {"latitude": latitude, "longitude": -9.14}} if latitude else {}
        return {"date": date, "start": start, "end": end, "kind": "sight", "title": title, "place": place}

    def test_jobs_follow_the_order_of_the_day(self):
        itinerary = self.itinerary()
        itinerary.add_item(self.item("Abends", "19:00", "20:30", 38.72))
        itinerary.add_item(self.item("Morgens", "10:00", "11:30", 38.73))
        jobs = day_ways.jobs(itinerary, "2027-05-22")
        self.assertEqual(
            [(job["origin"]["label"], job["destination"]["label"], job["position"]) for job in jobs],
            [("Unterkunft", "Morgens", 0), ("Morgens", "Abends", 1), ("Abends", "Unterkunft", None)],
        )
        self.assertEqual([job.get("arrive_by") for job in jobs],
                         ["2027-05-22T10:00:00+01:00", "2027-05-22T19:00:00+01:00", None])
        self.assertEqual(jobs[2]["depart_after"], "2027-05-22T20:30:00+01:00")
        # Free to leave when the entry before ends.
        self.assertEqual([job["free_from"] for job in jobs], [None, "11:30", None])

    def test_the_name_of_a_picked_accommodation_is_used(self):
        itinerary = self.itinerary(hotel=False)
        itinerary.set_place("accommodation", "Hotel do Chiado", dict(LISBON, source="places"),
                            info={"name": "Hotel do Chiado"})
        itinerary.add_item(self.item("Morgens", "10:00", "11:30", 38.73))
        self.assertEqual(day_ways.jobs(itinerary, "2027-05-22")[0]["origin"]["label"], "Hotel do Chiado")

    def test_entries_without_time_or_place_are_not_in_the_chain(self):
        itinerary = self.itinerary()
        itinerary.add_item(self.item("Ohne Zeit", None, None, 38.72))
        itinerary.add_item(self.item("Ohne Ort", "12:00", "13:00", None))
        itinerary.add_item(self.item("Mit beidem", "15:00", None, 38.73))
        stops, left_out = day_ways.chain(itinerary, "2027-05-22")
        self.assertEqual([(index, item["title"]) for index, item, _ in stops], [(1, "Mit beidem")])
        self.assertEqual([item["title"] for item in left_out], ["Ohne Ort", "Ohne Zeit"])
        jobs = day_ways.jobs(itinerary, "2027-05-22")
        # An entry without an end is left at the time it starts.
        self.assertEqual(jobs[-1]["depart_after"], "2027-05-22T15:00:00+01:00")
        self.assertEqual(jobs[0]["position"], 1)

    def test_no_connection_or_no_entries_needs_nothing(self):
        self.assertEqual(day_ways.jobs(Itinerary(), "2027-05-22"), [])
        self.assertEqual(day_ways.jobs(self.itinerary(), "2027-05-22"), [])
        planner = TripPlanner()
        self.assertTrue(day_ways.plan(self.itinerary(), "2027-05-22", planner))
        self.assertEqual(planner.ways, [])

    def test_plan_missing_plans_each_day_once(self):
        itinerary = self.itinerary()
        itinerary.add_item(self.item("A", "10:00", "11:00", 38.72))
        itinerary.add_item(self.item("B", "10:00", "11:00", 38.73, date="2027-05-23"))
        planner = TripPlanner()
        self.assertEqual(day_ways.plan_missing(itinerary, planner), [])
        self.assertEqual((sorted(itinerary.day_ways), len(planner.ways)), (["2027-05-22", "2027-05-23"], 4))
        self.assertEqual(day_ways.plan_missing(itinerary, planner), [])
        self.assertEqual(len(planner.ways), 4)
        # Removing the last entry of a day removes its ways.
        itinerary.remove_item(itinerary.day_items("2027-05-23")[0])
        day_ways.plan_missing(itinerary, planner)
        self.assertEqual(sorted(itinerary.day_ways), ["2027-05-22"])

    def test_a_planner_that_does_not_answer_stores_nothing(self):
        itinerary = self.itinerary()
        itinerary.add_item(self.item("A", "10:00", "11:00", 38.72))
        planner = TripPlanner()
        planner.short_ways_down = True
        self.assertEqual(day_ways.plan_missing(itinerary, planner), ["2027-05-22"])
        self.assertEqual(itinerary.day_ways, {})

    def test_changing_an_entry_drops_the_ways_of_its_day_only(self):
        itinerary = self.itinerary()
        itinerary.add_item(self.item("A", "10:00", "11:00", 38.72))
        itinerary.add_item(self.item("B", "10:00", "11:00", 38.73, date="2027-05-23"))
        day_ways.plan_missing(itinerary, TripPlanner())
        itinerary.add_item(self.item("C", "14:00", "15:00", 38.74))
        self.assertEqual(sorted(itinerary.day_ways), ["2027-05-23"])


class WayTextTests(SimpleTestCase):
    def way(self, **extra):
        return {
            "mode": "transit", "departure": "2027-05-22T09:30:00+01:00", "arrival": "2027-05-22T09:55:00+01:00",
            "duration_minutes": 25, "walk_minutes": 6, "is_estimate": False, "from": "Unterkunft",
            "to": "Castelo", "conflict_minutes": None,
            "legs": [{"mode": "walk"}, {"mode": "transit", "number": "737", "vehicle": "bus"}], **extra,
        }

    def test_public_transport_names_the_line_and_the_walk(self):
        text = texts.day_ways("2027-05-22", [self.way()], [], stay_known=True)
        self.assertEqual(text, "Wege am Samstag, 22.05.: 1 Weg geplant\n"
                               "   09:30–09:55 Uhr · Unterkunft → Castelo · 737 und 6 min zu Fuß · 25 min")

    def test_an_estimate_is_marked(self):
        way = self.way(mode="walk", is_estimate=True, walk_minutes=25, legs=[{"mode": "walk"}])
        self.assertIn("zu Fuß (geschätzt) · 25 min", texts.day_ways("2027-05-22", [way], [], stay_known=True))

    def test_nothing_to_say_is_none(self):
        self.assertIsNone(texts.day_ways("2027-05-22", [], [], stay_known=True))
        self.assertIsNone(texts.day_ways("2027-05-22", [], [], stay_known=False))

    def test_only_entries_without_a_time_is_no_block_of_its_own(self):
        # The agent asks for the time right below; a block "no ways yet" would only repeat that.
        self.assertIsNone(texts.day_ways("2027-05-22", [], [{"title": "Castelo"}], stay_known=True))

    def test_entries_without_a_time_are_named_next_to_the_ways_that_exist(self):
        text = texts.day_ways("2027-05-22", [self.way()], [{"title": "Castelo"}], stay_known=False)
        self.assertTrue(text.endswith(
            "   Ohne Uhrzeit oder Ort plane ich keinen Weg: Castelo.\n"
            "   Deine Unterkunft kenne ich noch nicht, deshalb fehlen die Wege von dort und zurück."
        ))
