"""Exercise Vite's API proxy, Django, PostgreSQL and the real dummy planner."""

import datetime
import json
import unittest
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


if __name__ == "__main__":
    unittest.main()
