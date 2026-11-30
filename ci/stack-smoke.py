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


if __name__ == "__main__":
    unittest.main()
