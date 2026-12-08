"""Exercise Vite's API proxy, Django, PostgreSQL and the real dummy planner."""

import datetime
import json
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def api(path, expected_status, data=None):
    body = None if data is None else json.dumps(data).encode()
    request = Request(
        f"http://frontend:3000/api/v1/{path}",
        data=body,
        headers={"Content-Type": "application/json", "Host": "localhost"},
    )
    with urlopen(request, timeout=20) as response:
        if response.status != expected_status:
            raise AssertionError(f"{path}: expected {expected_status}, got {response.status}")
        return json.load(response)


class StackSmokeTest(unittest.TestCase):
    def test_planning_session_through_frontend_proxy(self):
        self.assertEqual(api("health/", 200), {"status": "ok", "database": "ok"})
        places = api("places/", 200)["results"]
        self.assertTrue({"Berlin", "Lissabon"} <= {place["name"] for place in places})

        session = api("planning-sessions/", 201, {"title": "CI smoke test"})
        messages = f"planning-sessions/{session['id']}/messages/"
        year = datetime.date.today().year + 1
        turn = api(messages, 201, {
            "text": f"Ich will am 20.05.{year} zu zweit von Berlin nach Lissabon, nur Hinflug",
        })
        self.assertEqual(turn["missing_fields"], [])
        result = turn["reply"]["result"]
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["journeys"])
        legs = result["journeys"][0]["legs"]
        self.assertEqual(legs[0]["origin"], "Berlin")
        self.assertEqual(legs[-1]["destination"], "Lissabon")
        history = api(messages, 200)["results"]
        self.assertEqual([message["id"] for message in history], [
            turn["user_message"]["id"], turn["reply"]["id"],
        ])
        self.assertEqual(
            api(f"planning-sessions/{session['id']}/trip-state/", 200)["trip_state"], turn["trip_state"]
        )

    def test_trip_from_door_to_door(self):
        """Search, pick a connection, give two addresses: the stored trip has all three ways."""
        session = api("planning-sessions/", 201, {"title": "CI door to door"})
        messages = f"planning-sessions/{session['id']}/messages/"
        itinerary = f"planning-sessions/{session['id']}/itinerary/"
        year = datetime.date.today().year + 1
        turn = api(messages, 201, {
            "text": f"Ich will am 20.05.{year} alleine von Berlin nach Lissabon, nur Hinflug",
        })
        journey = turn["reply"]["result"]["journeys"][0]
        self.assertEqual(api(itinerary, 200)["status"], "empty")

        # A click on the connection, then the two addresses in the chat.
        api(messages, 201, {"fields": {"selected_journey": journey["id"]}})
        api(messages, 201, {"text": "Ich wohne in der Florastraße 10 in Pankow"})
        api(messages, 201, {"text": "Mein Hotel ist in der Rua Augusta 10 in Lissabon"})

        trip = api(itinerary, 200)
        self.assertEqual(trip["status"], "planned")
        self.assertEqual([route["kind"] for route in trip["routes"]], ["access", "main", "egress"])
        access, main, egress = trip["routes"]
        self.assertEqual(main["journey_id"], journey["id"])
        self.assertEqual(main["legs"][0]["origin"]["code"], "BER")
        # At the airport two hours before departure; leaving it after landing.
        self.assertLess(access["arrival"], main["departure"])
        self.assertGreater(egress["departure"], main["arrival"])
        self.assertTrue(trip["places"]["home"] and trip["places"]["accommodation"])
        self.assertTrue(all(leg["geometry"] for leg in access["legs"] + egress["legs"]))

        # The days there: a list of restaurants from the Places Service, one of them into the day.
        day = f"20.05.{year}"
        turn = api(messages, 201, {"text": f"Welche Restaurants gibt es am {day}?"})
        offered = turn["reply"]["suggestions"]
        self.assertEqual((offered["kind"], offered["date"]), ("restaurants", f"{year}-05-20"))
        self.assertTrue(offered["places"])
        self.assertTrue(all(place["sources"] == ["sample"] for place in offered["places"]))
        api(messages, 201, {"fields": {"picked_place": offered["places"][0]["id"]}})
        [item] = api(itinerary, 200)["items"]
        self.assertEqual((item["kind"], item["title"]), ("restaurant", offered["places"][0]["name"]))

    def test_round_trip_with_a_stay_from_a_list_and_a_day_changed_in_the_chat(self):
        """The ways back, an accommodation picked from a list, the ways of a day, changes by chat."""
        session = api("planning-sessions/", 201, {"title": "CI round trip"})
        messages = f"planning-sessions/{session['id']}/messages/"
        itinerary = f"planning-sessions/{session['id']}/itinerary/"
        year = datetime.date.today().year + 1
        turn = api(messages, 201, {
            "text": f"Ich will am 20.05.{year} alleine von Berlin nach Lissabon und am 27.05.{year} zurück",
        })
        journey = turn["reply"]["result"]["journeys"][0]
        api(messages, 201, {"fields": {"selected_journey": journey["id"]}})
        api(messages, 201, {"text": "Ich wohne in der Florastraße 10 in Pankow"})

        # No accommodation yet: hotels from the Places Service, without any price.
        turn = api(messages, 201, {"text": "Unterkunft suchen"})
        offered = turn["reply"]["suggestions"]
        self.assertEqual((offered["kind"], offered["category"], offered["date"]), ("accommodation", "hotel", None))
        self.assertTrue(offered["places"])
        self.assertTrue(all(place["category"] == "hotel" for place in offered["places"]))
        self.assertTrue(all(
            place["price_url"].startswith("https://www.booking.com/searchresults.html?") for place in offered["places"]
        ))
        self.assertIn(f"checkin={year}-05-20", offered["places"][0]["price_url"])
        self.assertNotIn("€", turn["reply"]["content"])
        api(messages, 201, {"fields": {"picked_place": offered["places"][0]["id"]}})

        trip = api(itinerary, 200)
        self.assertEqual(
            [route["kind"] for route in trip["routes"]],
            ["access", "main", "egress", "return_access", "return", "return_egress"],
        )
        self.assertEqual(trip["places"]["accommodation"]["info"]["name"], offered["places"][0]["name"])
        routes = {route["kind"]: route for route in trip["routes"]}
        # In time for the flight home, and home after it lands.
        self.assertLess(routes["return_access"]["arrival"], routes["return"]["departure"])
        self.assertGreater(routes["return_egress"]["departure"], routes["return"]["arrival"])
        self.assertTrue(all(route["state"] == "chosen" for route in trip["routes"]))

        # A day there: an appointment, then a restaurant for the day open in the plan.
        day = f"{year}-05-22"
        focus = {"selected_day": day}
        api(messages, 201, {"text": f"Am 22.05.{year} habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum"})
        turn = api(messages, 201, {"text": "Welche Restaurants gibt es?", "fields": focus})
        self.assertEqual(turn["reply"]["suggestions"]["date"], day)
        api(messages, 201, {"text": "Nummer 1 um 19 Uhr", "fields": focus})
        trip = api(itinerary, 200)
        self.assertEqual([item["kind"] for item in trip["items"]], ["appointment", "restaurant"])
        # Nothing is assumed about how the day starts and ends: only the way
        # between the two entries is planned.
        self.assertEqual(trip["day_ends"][day], {"start": "open", "end": "open"})
        self.assertEqual([way["position"] for way in trip["day_ways"][day]], [1])
        # A click in the plan says it; it appears in the chat as a sentence of the user.
        turn = api(messages, 201, {"fields": {"day_ends": {"date": day, "start": "stay"}}})
        self.assertIn("starte ich an der Unterkunft", turn["user_message"]["content"])
        self.assertIn("Tagesablauf am", turn["reply"]["content"])
        trip = api(itinerary, 200)
        self.assertEqual(trip["day_ends"][day], {"start": "stay", "end": "open"})
        self.assertEqual([way["position"] for way in trip["day_ways"][day]], [0, 1])
        api(messages, 201, {"fields": {"day_ends": {"date": day, "end": "stay"}}})
        trip = api(itinerary, 200)
        ways = trip["day_ways"][day]
        # Accommodation -> conference -> restaurant -> accommodation.
        self.assertEqual([way["position"] for way in ways], [0, 1, None])
        self.assertEqual(ways[0]["from"], offered["places"][0]["name"])
        self.assertTrue(all(leg["geometry"] for way in ways for leg in way["legs"]))
        self.assertTrue(all(way["mode"] in ("walk", "transit") for way in ways))

        # Changes go through the chat: move, remove, clear.
        turn = api(messages, 201, {"text": "Verschieb das Restaurant auf 20 Uhr", "fields": focus})
        self.assertIn("Verschoben:", turn["reply"]["content"])
        self.assertEqual(api(itinerary, 200)["items"][1]["start"], "20:00")
        turn = api(messages, 201, {"text": "Streich das Restaurant", "fields": focus})
        self.assertIn("Gestrichen:", turn["reply"]["content"])
        trip = api(itinerary, 200)
        self.assertEqual([item["kind"] for item in trip["items"]], ["appointment"])
        self.assertEqual(len(trip["day_ways"][day]), 2)

        # An entry without a time is an open idea: no way, until a click gives it a time.
        turn = api(messages, 201, {"text": "Welche Sehenswürdigkeiten gibt es?", "fields": focus})
        sight = turn["reply"]["suggestions"]["places"][0]
        api(messages, 201, {"fields": {"picked_place": sight["id"], **focus}})
        trip = api(itinerary, 200)
        idea = trip["items"][-1]
        self.assertEqual((idea["title"], idea["start"]), (sight["name"], None))
        self.assertEqual(len(trip["day_ways"][day]), 2)
        # A click comes without a text: both together are refused.
        with self.assertRaises(HTTPError) as refused:
            api(messages, 201, {"text": "um 8", "fields": {"entry": {"date": day, "title": sight["name"], "start": "08:00"}}})
        self.assertEqual(refused.exception.code, 400)
        refused.exception.close()
        turn = api(messages, 201, {"fields": {"entry": {"date": day, "title": sight["name"], "start": "08:00"}}})
        self.assertIn("08:00", turn["user_message"]["content"])
        self.assertIn("Eingetragen:", turn["reply"]["content"])
        trip = api(itinerary, 200)
        self.assertEqual([item["start"] for item in trip["items"]], ["08:00", "10:00"])
        self.assertEqual(len(trip["day_ways"][day]), 3)
        api(messages, 201, {"fields": {"entry": {"date": day, "title": sight["name"], "remove": True}}})
        self.assertEqual([item["kind"] for item in api(itinerary, 200)["items"]], ["appointment"])
        api(messages, 201, {"text": "Mach den Tag wieder leer", "fields": focus})
        trip = api(itinerary, 200)
        self.assertEqual((trip["items"], trip["day_ways"]), ([], {}))
        # The flights and the four ways are untouched by all of that.
        self.assertEqual(len(trip["routes"]), 6)

    def test_a_way_chosen_by_a_click(self):
        """The ways come as answers to click; a click changes the stored way."""
        session = api("planning-sessions/", 201, {"title": "CI way choices"})
        messages = f"planning-sessions/{session['id']}/messages/"
        year = datetime.date.today().year + 1
        turn = api(messages, 201, {
            "text": f"Ich will am 20.05.{year} alleine von Berlin nach Lissabon, nur Hinflug",
        })
        api(messages, 201, {"fields": {"selected_journey": turn["reply"]["result"]["journeys"][0]["id"]}})
        turn = api(messages, 201, {"text": "Ich wohne in der Florastraße 10 in Pankow"})
        (choice,) = turn["reply"]["choices"]
        self.assertEqual(choice["kind"], "access")
        planned = [option for option in choice["options"] if option["chosen"]]
        self.assertEqual([option["mode"] for option in planned], ["transit"])
        self.assertIn("mode:taxi", [option["key"] for option in choice["options"]])

        turn = api(messages, 201, {"fields": {"way_choices": {"access": "mode:taxi"}}})
        # The click is in the chat as a sentence of the user.
        self.assertEqual(turn["user_message"]["content"], "Zum Flughafen nehme ich ein Taxi.")
        self.assertIn("Weg zum Flughafen (Taxi)", turn["reply"]["content"])
        trip = api(f"planning-sessions/{session['id']}/itinerary/", 200)
        self.assertEqual(trip["routes"][0]["mode"], "taxi")
        self.assertEqual(trip["modes"]["access"], "taxi")
        # The plan carries the same question with the answer that is planned now.
        (asked,) = trip["way_choices"]
        self.assertEqual(asked["kind"], "access")
        self.assertEqual([option["key"] for option in asked["options"] if option["chosen"]], ["mode:taxi"])

    def test_the_tool_server_answers_the_backend(self):
        """The MCP server, asked with the client the Main-Agent uses when the LLM leads."""
        import os

        from agent.toolbox import McpToolBox

        box = McpToolBox(os.environ["MCP_SERVER_URL"], timeout_seconds=15)
        self.assertEqual({tool.name for tool in box.tools()}, {
            # The guided chat uses the first two (agent/conversation.py), the agentic mode all of them.
            "search_places", "find_location",
            "search_flights", "transit_connections", "taxi_estimate", "plan_door_to_door",
        })
        found = box.call("search_places", {
            "kind": "accommodation", "latitude": 38.7223, "longitude": -9.1393, "category": "hotel", "limit": 2,
        })
        self.assertEqual(found["status"], "ok")
        self.assertTrue(found["places"])
        self.assertTrue(all(place["category"] == "hotel" for place in found["places"]))
        self.assertGreater(found["radius_km"], 0)
        # The same search further down the list gives other places.
        if found["has_more"]:
            more = box.call("search_places", {**found["query"], "offset": len(found["places"])})
            self.assertFalse({place["id"] for place in more["places"]} & {place["id"] for place in found["places"]})
        # An address becomes a point through the Journey Planner.
        place = box.call("find_location", {"query": "Rua Augusta 10, Lissabon"})
        self.assertEqual(place["status"], "ok")
        self.assertTrue(place["results"])


if __name__ == "__main__":
    unittest.main()
