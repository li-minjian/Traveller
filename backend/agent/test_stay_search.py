"""Tests for the search for an accommodation: the list, the pick, and what the
agent says about prices.

The map data knows no room prices and no free rooms. The agent therefore
lists places to stay with stars and web site, adds a link where the user can
look the prices up, and never names a price itself.

No LLM and no Journey Planner: the rule-based OfflineLLM reads the messages,
the planner is the stub of the day-way tests.
"""

from urllib.parse import parse_qs, urlparse

from django.test import SimpleTestCase, override_settings

from agent import day_plan, local_info, texts
from agent.planner_client import PlannerUnavailable
from agent.test_day_ways import HOME, HOTEL, STAYS, Conversation
from llm.offline import extract


@override_settings(LLM_PROVIDER="offline")
class StaySearchTests(Conversation):
    with_hotel = False

    def setUp(self):
        super().setUp()
        self.say(HOME)

    def accommodation(self):
        return self.plan()["places"]["accommodation"]

    def test_the_question_for_the_accommodation_offers_the_search(self):
        reply = self.client.get(self.url).json()["results"][-1]
        self.assertIn("schreib „Unterkunft suchen“ und ich zeige dir Hotels und andere Unterkünfte", reply["content"])

    def test_from_the_search_to_the_ways(self):
        # 1. The list: around the middle of the city, nearest first, no prices.
        reply = self.say("Unterkunft suchen")
        search = self.planner.place_searches[-1]
        # Without a wish for a kind, hotels are listed.
        self.assertEqual((search["kind"], search["limit"], search["category"]), ("accommodation", 6, "hotel"))
        self.assertEqual(self.planner.geocodes[-1], ("Lissabon", None))
        content = reply["content"]
        self.assertIn(
            "Hotels in der Nähe von Rua Augusta 10, 1100-053 Lisboa:\n"
            "1. Hotel do Chiado · Hotel · 4 Sterne · 210 m · Rua Nova do Almada 114, Lisboa\n"
            "2. Lisbon Lounge Hostel · Hostel · 480 m",
            content,
        )
        self.assertTrue(content.endswith(texts.PLACE_LIST_CLOSING["accommodation"]))
        self.assertIn("Preise und freie Zimmer stehen nicht in diesen Daten", content)
        # No amount of money anywhere in the answer.
        self.assertNotIn("€", content)
        self.assertNotIn("EUR", content)
        suggestions = reply["suggestions"]
        self.assertEqual((suggestions["kind"], suggestions["date"], suggestions["time"], suggestions["category"]),
                         ("accommodation", None, None, "hotel"))
        self.assertEqual([place["id"] for place in suggestions["places"]], ["osm-N301", "osm-N303"])
        # Nothing is stored yet, and the phrase was not taken as an address.
        self.assertIsNone(self.accommodation())
        self.assertNotIn(("Unterkunft suchen", "Lissabon"), self.planner.geocodes)

        # 2. Each place has a link to look the prices up for exactly these nights.
        link = urlparse(suggestions["places"][0]["price_url"])
        self.assertEqual((link.scheme, link.netloc, link.path), ("https", "www.booking.com", "/searchresults.html"))
        self.assertEqual(parse_qs(link.query), {
            "ss": ["Hotel do Chiado, Lissabon"], "checkin": ["2027-05-20"], "checkout": ["2027-05-27"],
            "group_adults": ["2"],
        })

        # 3. The pick by number: stored with what is known, both ways planned.
        self.planner.ways.clear()
        reply = self.say("Nummer 1")
        self.assertIn("Unterkunft: Hotel do Chiado, Rua Nova do Almada 114, Lisboa", reply["content"])
        self.assertIn("Zur Unterkunft gibt es diese Möglichkeiten:", reply["content"])
        self.assertIn("Für den Rückweg zum Flughafen am 27.05. gibt es diese Möglichkeiten:", reply["content"])
        self.assertTrue(reply["content"].endswith(texts.PLAN_DONE))
        stay = self.accommodation()
        self.assertEqual((stay["address"], stay["latitude"], stay["longitude"], stay["source"]),
                         ("Hotel do Chiado", 38.7108, -9.1392, "places"))
        self.assertEqual(stay["info"], {
            "id": "osm-N301", "name": "Hotel do Chiado", "category": "hotel", "stars": 4.0,
            "website": "https://example.org/chiado", "phone": "+351 213 256 100",
            "address": "Rua Nova do Almada 114, Lisboa", "price_url": suggestions["places"][0]["price_url"],
        })
        # No address search for a place that came with its coordinates.
        self.assertNotIn(("Hotel do Chiado", "Lissabon"), self.planner.geocodes)
        ends = [(way["origin"]["label"], way["destination"]["label"]) for way in self.planner.ways]
        self.assertEqual(sorted(ends), [
            ("Aeroporto de Lisboa", "Hotel do Chiado, Rua Nova do Almada 114, Lisboa"),
            ("Hotel do Chiado, Rua Nova do Almada 114, Lisboa", "Aeroporto de Lisboa"),
        ])
        self.assertEqual([route["kind"] for route in self.plan()["routes"]],
                         ["access", "main", "egress", "return_access", "return", "return_egress"])
        # An accommodation is not an entry of a day.
        self.assertEqual(self.items(), [])

    def test_a_click_on_a_card_picks_too(self):
        self.say("Ich habe noch kein Hotel")
        reply = self.say(picked_place="osm-N303")
        self.assertIn("Unterkunft: Lisbon Lounge Hostel", reply["content"])
        stay = self.accommodation()
        self.assertEqual((stay["label"], stay["info"]["category"]), ("Lisbon Lounge Hostel", "hostel"))
        # Unknown values are left out instead of stored as null.
        self.assertNotIn("stars", stay["info"])
        self.assertNotIn("website", stay["info"])

    def test_an_area_the_user_names_is_looked_up(self):
        self.planner.spots["Alfama"] = [{"label": "Alfama, Lisboa", "latitude": 38.7118, "longitude": -9.1300}]
        reply = self.say("Zeig mir Hotels in Alfama")
        self.assertEqual(self.planner.geocodes[-1], ("Alfama", "Lissabon"))
        self.assertEqual(self.planner.place_searches[-1]["center"]["label"], "Alfama, Lisboa")
        self.assertIn("Hotels in der Nähe von Alfama, Lisboa:", reply["content"])
        self.assertIsNone(self.accommodation())

    def test_another_kind_of_accommodation_can_be_asked_for(self):
        self.say("Unterkunft suchen")
        reply = self.say("Lieber Hostels")
        self.assertEqual(self.planner.place_searches[-1]["category"], "hostel")
        self.assertIn("Hostels in der Nähe von", reply["content"])
        self.assertEqual(reply["suggestions"]["category"], "hostel")
        reply = self.say("Zeig mir alle Unterkünfte")
        self.assertIsNone(self.planner.place_searches[-1]["category"])
        self.assertIn("Unterkünfte in der Nähe von", reply["content"])
        self.say("Welche Ferienwohnungen gibt es in Alfama?")
        self.assertEqual(self.planner.place_searches[-1]["category"], "apartment")
        self.assertIsNone(self.accommodation())

    def test_a_number_outside_the_list_is_explained(self):
        self.say("Unterkunft suchen")
        reply = self.say("Nummer 5")
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Auswahl aus der Liste.", reply["content"])
        self.assertIsNone(self.accommodation())
        self.assertEqual(self.items(), [])

    def test_a_place_that_is_not_in_the_list_is_rejected(self):
        self.say("Unterkunft suchen")
        response = self.post(picked_place="osm-N999")
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.accommodation())

    def test_nothing_found_and_a_search_that_is_down_are_explained(self):
        self.planner.places["accommodation"] = []
        reply = self.say("Unterkunft suchen")
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Vorschläge.", reply["content"])
        self.assertIsNone(reply["suggestions"])
        self.planner.places_down = True
        reply = self.say("Unterkunft suchen")
        self.assertIn("Vorschläge", reply["content"])
        self.assertIsNone(self.accommodation())

    def test_an_address_still_works_without_the_search(self):
        reply = self.say(HOTEL)
        self.assertIn("Unterkunft: Rua Augusta 10, 1100-053 Lisboa", reply["content"])
        self.assertEqual(self.accommodation()["info"], {})
        self.assertEqual(self.planner.place_searches, [])

    def test_another_accommodation_replaces_the_first(self):
        self.say(HOTEL)
        self.say("Such mir doch lieber ein Hotel")
        self.planner.ways.clear()
        reply = self.say("Nummer 2")
        self.assertIn("Unterkunft: Lisbon Lounge Hostel", reply["content"])
        self.assertEqual(self.accommodation()["label"], "Lisbon Lounge Hostel")
        # Only the two ways of the accommodation are planned again.
        self.assertEqual(len(self.planner.ways), 2)

    def test_after_a_list_of_sights_a_number_is_an_entry_not_an_accommodation(self):
        self.say("Unterkunft suchen")
        self.say("Was kann ich mir am 22.05.2027 ansehen?")
        self.say("Nummer 1 um 10 Uhr")
        self.assertIsNone(self.accommodation())
        self.assertEqual([item["title"] for item in self.items()], ["Castelo de São Jorge"])


@override_settings(LLM_PROVIDER="offline")
class StaySearchBeforeAChoiceTests(SimpleTestCase):
    def test_without_a_connection_there_are_no_nights_to_search_for(self):
        from planning.itinerary import Itinerary

        class State:
            @staticmethod
            def value(name):
                return {"destination": "Lissabon", "travelers": 2}[name]

        step = day_plan.advance(Itinerary(), {"suggest_kind": "accommodation"}, state=State, planner=None)
        self.assertIn("No connection is chosen yet", step.problems["day_plan"])


class StayPickTests(SimpleTestCase):
    """day_plan.stay_pick: which pick is an accommodation."""

    LIST = {"kind": "accommodation", "places": STAYS}

    def test_by_number_and_by_id(self):
        self.assertEqual(day_plan.stay_pick({"picked_place": 2}, self.LIST, None), (STAYS[1], None))
        self.assertEqual(day_plan.stay_pick({}, self.LIST, "osm-N301"), (STAYS[0], None))

    def test_a_number_outside_the_list_has_a_reason(self):
        place, reason = day_plan.stay_pick({"picked_place": 0}, self.LIST, None)
        self.assertIsNone(place)
        self.assertIn("from 1 to 2", reason)

    def test_no_pick_and_other_lists_are_nothing(self):
        self.assertEqual(day_plan.stay_pick({}, self.LIST, None), (None, None))
        self.assertEqual(day_plan.stay_pick({"picked_place": 1}, {"kind": "sights", "places": STAYS}, None), (None, None))
        self.assertEqual(day_plan.stay_pick({"picked_place": 1}, None, None), (None, None))


class PriceLinkTests(SimpleTestCase):
    def query(self, **options):
        defaults = {"check_in": "2027-05-20", "check_out": "2027-05-27", "travelers": 2}
        return parse_qs(urlparse(local_info.price_check_url("Hotel Über den Dächern", "Lissabon", **{**defaults, **options})).query)

    def test_name_city_nights_and_people(self):
        self.assertEqual(self.query(), {
            "ss": ["Hotel Über den Dächern, Lissabon"], "checkin": ["2027-05-20"], "checkout": ["2027-05-27"],
            "group_adults": ["2"],
        })

    def test_a_one_way_trip_has_no_nights(self):
        self.assertEqual(self.query(check_out=None), {"ss": ["Hotel Über den Dächern, Lissabon"], "group_adults": ["2"]})

    def test_the_same_day_is_no_night(self):
        self.assertNotIn("checkin", self.query(check_out="2027-05-20"))

    def test_the_link_is_safe_to_put_into_a_page(self):
        url = local_info.price_check_url('A "B" & C', "Lissabon", check_in=None, check_out=None, travelers=None)
        self.assertEqual(url, "https://www.booking.com/searchresults.html?ss=A+%22B%22+%26+C%2C+Lissabon")


class StayTextTests(SimpleTestCase):
    def test_half_stars_and_unknown_kinds(self):
        self.assertEqual(texts.stay_row(1, {"name": "A", "category": "hotel", "stars": 3.5, "distance_m": 1500}),
                         "1. A · Hotel · 3,5 Sterne · 1,5 km")
        self.assertEqual(texts.stay_row(2, {"name": "B", "category": "camp_site"}), "2. B · Unterkunft")

    def test_the_heading_names_the_kind(self):
        place = [{"name": "A", "category": "hostel"}]
        self.assertTrue(texts.stay_list(place, "Alfama", "hostel").startswith("Hostels in der Nähe von Alfama:"))
        self.assertTrue(texts.stay_list(place, "Alfama", "guest_house").startswith("Pensionen in der Nähe"))
        self.assertTrue(texts.stay_list(place, "Alfama").startswith("Unterkünfte in der Nähe"))

    def test_the_closing_never_promises_a_booking(self):
        closing = texts.PLACE_LIST_CLOSING["accommodation"]
        self.assertIn("Buchen musst du selbst", closing)
        self.assertIn("nach Entfernung sortiert", closing)


class StayReadingTests(SimpleTestCase):
    """llm/offline.py: the words for "I have no place to stay yet"."""

    def read(self, text, asked=None):
        data = extract(text, asked=asked)
        return day_plan.extras(data), data

    def test_wordings(self):
        for text in ("Unterkunft suchen", "Ich habe noch kein Hotel", "Such mir bitte eine Unterkunft",
                     "Welche Hotels gibt es?", "Ich habe noch keine Unterkunft", "Hotel suchen"):
            with self.subTest(text=text):
                found, data = self.read(text, asked="accommodation_address")
                kind = found.pop("stay_type", None)
                self.assertEqual(kind, "hotel" if "hotel" in text.lower() else None)
                self.assertEqual(found, {"suggest_kind": "accommodation"})
                # The phrase is not the address the agent asked for.
                self.assertIsNone(data["accommodation_address"])

    def test_an_area(self):
        found, data = self.read("Zeig mir Hotels in Alfama", asked="accommodation_address")
        self.assertEqual(found, {"suggest_kind": "accommodation", "suggest_near": "Alfama", "stay_type": "hotel"})
        self.assertEqual((data["origin"], data["destination"], data["accommodation_address"]), (None, None, None))
        found, _ = self.read("Welche Unterkünfte gibt es in der Nähe vom Kongresszentrum?")
        self.assertEqual(found, {"suggest_kind": "accommodation", "suggest_near": "Kongresszentrum"})

    def test_kinds_of_accommodation(self):
        for text, kind in (("Lieber Hostels", "hostel"), ("Gibt es Pensionen in Alfama?", "guest_house"),
                           ("Such mir eine Ferienwohnung", "apartment"), ("Zeig mir alle Unterkünfte", "any"),
                           ("Zeig mir Hotels", "hotel")):
            with self.subTest(text=text):
                found, _ = self.read(text, asked="picked_place")
                self.assertEqual((found["suggest_kind"], found["stay_type"]), ("accommodation", kind))
                # After a list, a word for a kind is a new search and not a pick.
                self.assertNotIn("picked_place", found)
        self.assertEqual(day_plan.extras({"stay_type": "castle"}), {})

    def test_an_address_stays_an_address(self):
        found, data = self.read("Mein Hotel ist in der Rua Augusta 10 in Lissabon", asked="accommodation_address")
        self.assertEqual(found, {})
        self.assertEqual(data["accommodation_address"], "Rua Augusta 10, Lissabon")
        _, data = self.read("Hotel Avenida Palace", asked="accommodation_address")
        self.assertEqual(data["accommodation_address"], "Hotel Avenida Palace")

    def test_a_pick_from_a_list_of_accommodation(self):
        found, _ = self.read("Ich nehme das zweite Hotel", asked="picked_place")
        self.assertEqual(found, {"picked_place": 2})


class PlannerDownTests(SimpleTestCase):
    def test_the_address_search_being_down_is_a_problem_not_a_crash(self):
        from planning.itinerary import Itinerary
        from agent.tests import example

        class Planner:
            def geocode(self, query, near=None):
                raise PlannerUnavailable("down")

        class State:
            @staticmethod
            def value(name):
                return {"destination": "Lissabon", "travelers": 2}[name]

        itinerary = Itinerary()
        itinerary.choose_main(example("response_round_trip.json")["journeys"][0])
        step = day_plan.advance(itinerary, {"suggest_kind": "accommodation"}, state=State, planner=Planner())
        self.assertIn("cannot be reached", step.problems["suggest_near"])
        self.assertIsNone(step.suggestions)
