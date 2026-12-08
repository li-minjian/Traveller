import datetime
import email.message
import unittest
import urllib.error
import urllib.parse

from components.geo import Point
from components.testing import BERLIN_TZ, answers
from components.transit import TransitousClient, TransitQuery, TransitUnavailable, decode_polyline

HOME = Point(52.5216, 13.4113, "Alexanderplatz 1")
AIRPORT = Point(52.3647, 13.5096, "Flughafen BER", "BER")
DEADLINE = datetime.datetime(2026, 12, 13, 9, 20, tzinfo=BERLIN_TZ)


def leg(mode, start, end, begins, ends, **extra):
    def place(name, lat, lon):
        return {"name": name, "lat": lat, "lon": lon, "tz": "Europe/Berlin"}

    return {"mode": mode, "from": place(*start), "to": place(*end), "startTime": begins, "endTime": ends,
            "distance": 1500.0, "legGeometry": {"points": "", "precision": 7}, **extra}


START, STATION, STOP, END = (
    ("START", 52.5216, 13.4113), ("S+U Alexanderplatz", 52.5215, 13.4112),
    ("Flughafen BER", 52.3643, 13.5096), ("END", 52.3647, 13.5096),
)
ANSWER = {
    "itineraries": [
        # A coach is no local transport.
        {"startTime": "2026-12-13T07:05:00Z", "endTime": "2026-12-13T08:04:00Z", "legs": [
            leg("COACH", START, STOP, "2026-12-13T07:05:00Z", "2026-12-13T08:04:00Z")]},
        {"startTime": "2026-12-13T07:31:00Z", "endTime": "2026-12-13T08:19:00Z", "legs": [
            leg("WALK", START, STATION, "2026-12-13T07:31:00Z", "2026-12-13T07:33:00Z"),
            leg("REGIONAL_RAIL", STATION, STOP, "2026-12-13T07:33:00Z", "2026-12-13T08:05:00Z",
                routeShortName="RE7", agencyName="DB Regio"),
            leg("WALK", STOP, END, "2026-12-13T08:05:00Z", "2026-12-13T08:19:00Z"),
        ]},
        # Arrives after the deadline.
        {"startTime": "2026-12-13T07:50:00Z", "endTime": "2026-12-13T08:40:00Z", "legs": [
            leg("BUS", START, STOP, "2026-12-13T07:50:00Z", "2026-12-13T08:40:00Z")]},
    ],
    "direct": [{"startTime": "2026-12-13T03:00:00Z", "endTime": "2026-12-13T07:00:00Z", "legs": [
        leg("WALK", START, END, "2026-12-13T03:00:00Z", "2026-12-13T07:00:00Z")]}],
}


class QueryTests(unittest.TestCase):
    def test_exactly_one_time(self):
        for times in ({}, {"arrive_by": DEADLINE, "depart_after": DEADLINE}):
            with self.subTest(times=times), self.assertRaises(ValueError):
                TransitQuery(HOME, AIRPORT, **times)


class TransitousTests(unittest.TestCase):
    def test_only_local_transport_that_keeps_the_time_normalised_to_routes(self):
        opener = answers(ANSWER)
        answer = TransitousClient("agent", opener=opener).search(TransitQuery(HOME, AIRPORT, arrive_by=DEADLINE))
        self.assertEqual(len(answer.connections), 1)
        ride = answer.connections[0]
        self.assertEqual((ride["mode"], ride["source"], ride["is_estimate"]), ("transit", "transitous", False))
        self.assertEqual([item["mode"] for item in ride["legs"]], ["walk", "transit", "walk"])
        self.assertEqual((ride["legs"][1]["vehicle"], ride["legs"][1]["line"]), ("regional_rail", "RE7"))
        # Transitous says START and END; the caller's names are used there.
        self.assertEqual(ride["legs"][0]["origin"]["name"], "Alexanderplatz 1")
        self.assertEqual(ride["departure"], "2026-12-13T08:31:00+01:00")
        self.assertEqual(answer.walk["mode"], "walk")
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(opener.calls[0]["url"]).query)
        self.assertEqual((params["arriveBy"], params["time"]), (["true"], ["2026-12-13T08:20:00Z"]))

    def test_walk_only_does_not_read_the_connections(self):
        answer = TransitousClient("agent", opener=answers(ANSWER)).search(
            TransitQuery(HOME, AIRPORT, arrive_by=DEADLINE, include_connections=False)
        )
        self.assertEqual(answer.connections, ())
        self.assertIsNotNone(answer.walk)

    def test_nothing_found_is_an_empty_answer(self):
        answer = TransitousClient("agent", opener=answers({"itineraries": [], "direct": []})).search(
            TransitQuery(HOME, AIRPORT, depart_after=DEADLINE)
        )
        self.assertEqual((answer.connections, answer.walk), ((), None))

    def test_no_answer_is_unavailable_never_an_estimate(self):
        for failure in (OSError("timeout"), ValueError("bad json"), {"itineraries": [{"no": "times"}]}):
            with self.subTest(failure=failure), self.assertRaises(TransitUnavailable):
                TransitousClient("agent", opener=answers(failure)).search(
                    TransitQuery(HOME, AIRPORT, arrive_by=DEADLINE)
                )


    def test_too_many_requests_at_once_is_asked_again(self):
        waits = []
        replies = [_too_many(retry_after="1"), _too_many(), ANSWER]

        def opener(url, headers, timeout):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        answer = TransitousClient("agent", opener=opener, sleep=waits.append).search(
            TransitQuery(HOME, AIRPORT, arrive_by=DEADLINE))
        self.assertEqual([route["legs"][1]["line"] for route in answer.connections], ["RE7"])
        # Retry-After when given, else 0.5 s, then 1 s.
        self.assertEqual(waits, [1.0, 1.0])

    def test_still_too_many_requests_is_unavailable(self):
        waits = []
        with self.assertRaises(TransitUnavailable):
            TransitousClient("agent", opener=answers(_too_many()), sleep=waits.append).search(
                TransitQuery(HOME, AIRPORT, arrive_by=DEADLINE))
        self.assertEqual(waits, [0.5, 1.0])

    def test_other_http_errors_are_not_repeated(self):
        opener = answers(urllib.error.HTTPError("https://api.transitous.org", 500, "error", {}, None))
        with self.assertRaises(TransitUnavailable):
            TransitousClient("agent", opener=opener, sleep=self.fail).search(
                TransitQuery(HOME, AIRPORT, arrive_by=DEADLINE))
        self.assertEqual(len(opener.calls), 1)


def _too_many(retry_after=None):
    headers = email.message.Message()
    if retry_after:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://api.transitous.org", 429, "Too Many Requests", headers, None)


class PolylineTests(unittest.TestCase):
    def test_reference_example(self):
        points = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        self.assertEqual(points, [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)])


if __name__ == "__main__":
    unittest.main()
