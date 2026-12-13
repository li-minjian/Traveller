"""Tests for addresses and local ways. No network: Photon and Transitous are
replaced by functions that return recorded answers."""

import datetime

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient

from planner.providers import ProviderError, get_geocoder, get_local_routes
from planner.providers.geocoding import DummyGeocoder, PhotonGeocoder
from planner.providers.local_routes import (
    EstimateRoutes,
    TransitousRoutes,
    decode_polyline,
    default_option,
    distance_km,
)

BERLIN = datetime.timezone(datetime.timedelta(hours=1))
HOME = {"latitude": 52.5216, "longitude": 13.4113, "label": "Alexanderplatz 1"}
AIRPORT = {"latitude": 52.3667, "longitude": 13.5033, "label": "Flughafen BER"}
DEADLINE = datetime.datetime(2026, 12, 13, 9, 20, tzinfo=BERLIN)

PHOTON = {"features": [
    {"geometry": {"coordinates": [13.4112804, 52.5215661]},
     "properties": {"name": "Alexanderplatz", "street": "Dircksenstraße", "housenumber": "2",
                    "postcode": "10179", "city": "Berlin", "country": "Deutschland"}},
    {"geometry": {"coordinates": [13.4, 52.5]}, "properties": {"name": "Berlin", "city": "Berlin"}},
    {"geometry": None, "properties": {}},
]}


def leg(mode, start, end, begins, ends, **extra):
    def place(name, lat, lon):
        return {"name": name, "lat": lat, "lon": lon, "tz": "Europe/Berlin"}

    return {"mode": mode, "from": place(*start), "to": place(*end), "startTime": begins, "endTime": ends,
            "distance": 1500.0, "legGeometry": {"points": "", "precision": 7}, **extra}


def itinerary(begins, ends, legs):
    return {"startTime": begins, "endTime": ends, "duration": 0, "transfers": 0, "legs": legs}


START, STATION, CHANGE, STOP = (
    ("START", 52.5216, 13.4113), ("S+U Alexanderplatz", 52.5215, 13.4112),
    ("S Ostkreuz", 52.5031, 13.4690), ("Flughafen BER", 52.3643, 13.5096),
)
TRANSITOUS = {"itineraries": [
    # Leaves earliest: not the best choice for a deadline.
    itinerary("2026-12-13T07:05:00Z", "2026-12-13T08:04:00Z", [
        leg("COACH", START, STOP, "2026-12-13T07:05:00Z", "2026-12-13T08:04:00Z", routeShortName="060"),
    ]),
    itinerary("2026-12-13T07:31:00Z", "2026-12-13T08:19:00Z", [
        leg("WALK", START, STATION, "2026-12-13T07:31:00Z", "2026-12-13T07:33:00Z"),
        leg("REGIONAL_RAIL", STATION, CHANGE, "2026-12-13T07:33:00Z", "2026-12-13T07:41:00Z",
            routeShortName="RE2", agencyName="DB Regio"),
        leg("WALK", CHANGE, CHANGE, "2026-12-13T07:41:00Z", "2026-12-13T07:44:00Z"),
        leg("REGIONAL_RAIL", CHANGE, STOP, "2026-12-13T07:46:00Z", "2026-12-13T08:05:00Z", routeShortName="RB32"),
        leg("WALK", STOP, ("END", 52.3667, 13.5033), "2026-12-13T08:05:00Z", "2026-12-13T08:19:00Z"),
    ]),
    # Arrives after the deadline: must not be used.
    itinerary("2026-12-13T07:50:00Z", "2026-12-13T08:40:00Z", [
        leg("BUS", START, STOP, "2026-12-13T07:50:00Z", "2026-12-13T08:40:00Z"),
    ]),
]}


def answers(value):
    """A fake HTTP call that returns `value` (or raises it) and records the URL."""
    calls = []

    def opener(url, headers, timeout):
        calls.append({"url": url, "headers": headers})
        if isinstance(value, Exception):
            raise value
        return value

    opener.calls = calls
    return opener


class DummyGeocoderTests(SimpleTestCase):
    def test_same_address_same_point_near_the_city(self):
        first = DummyGeocoder().geocode("Florastraße 10, Berlin")[0]
        self.assertEqual(first, DummyGeocoder().geocode("Florastraße 10, Berlin")[0])
        self.assertLess(distance_km(first, {"latitude": 52.52, "longitude": 13.40}), 6)
        self.assertEqual(first["source"], "dummy")

    def test_city_hint_places_an_address_without_city(self):
        point = DummyGeocoder().geocode("Rua de São Miguel 12", near="Lissabon")[0]
        self.assertLess(distance_km(point, {"latitude": 38.72, "longitude": -9.14}), 6)

    def test_unknown_place_finds_nothing(self):
        self.assertEqual(DummyGeocoder().geocode("Hauptstraße 1"), [])


class PhotonTests(SimpleTestCase):
    def test_reads_label_and_coordinates(self):
        opener = answers(PHOTON)
        results = PhotonGeocoder("test-agent", opener=opener).geocode("Alexanderplatz 1", near="Berlin")
        self.assertEqual(results[0], {
            "label": "Alexanderplatz, Dircksenstraße 2, 10179 Berlin, Deutschland",
            "latitude": 52.521566, "longitude": 13.41128, "source": "photon",
        })
        self.assertEqual(len(results), 2)  # the broken feature is skipped
        call = opener.calls[0]
        self.assertIn("q=Alexanderplatz+1", call["url"])
        self.assertIn("lat=52.52", call["url"])
        self.assertEqual(call["headers"], {"User-Agent": "test-agent"})

    def test_no_answer_is_a_provider_error(self):
        for failure in (OSError("timeout"), ValueError("no json")):
            with self.subTest(failure=failure), self.assertRaises(ProviderError):
                PhotonGeocoder("test-agent", opener=answers(failure)).geocode("x")
        with self.assertRaises(ProviderError):
            PhotonGeocoder("test-agent", opener=answers({"unexpected": True})).geocode("x")


class EstimateTests(SimpleTestCase):
    def test_arrive_by_counts_back_from_the_deadline(self):
        route = EstimateRoutes().route(HOME, AIRPORT, arrive_by=DEADLINE)
        self.assertEqual(route["arrival"], "2026-12-13T09:20:00+01:00")
        self.assertEqual(route["departure"], "2026-12-13T08:15:00+01:00")
        self.assertEqual(route["duration_minutes"], 65)
        self.assertTrue(route["is_estimate"])
        self.assertEqual(route["source"], "estimate")
        only = route["legs"][0]
        self.assertEqual(only["mode"], "transit")
        self.assertIsNone(only["price"])
        self.assertEqual(only["geometry"], [[52.5216, 13.4113], [52.3667, 13.5033]])
        self.assertEqual(only["origin"]["name"], "Alexanderplatz 1")

    def test_depart_after_counts_forward(self):
        route = EstimateRoutes().route(AIRPORT, HOME, depart_after=DEADLINE, mode="car")
        self.assertEqual(route["departure"], "2026-12-13T09:20:00+01:00")
        self.assertEqual(route["arrival"], "2026-12-13T10:00:00+01:00")

    def test_taxi_gets_an_estimated_price(self):
        only = EstimateRoutes().route(HOME, AIRPORT, arrive_by=DEADLINE, mode="taxi")["legs"][0]
        self.assertEqual(only["price"], {"amount": 61.0, "currency": "EUR", "basis": "trip_total"})
        self.assertTrue(only["is_price_estimate"])


class TransitousTests(SimpleTestCase):
    def test_takes_local_transport_that_meets_the_deadline(self):
        opener = answers(TRANSITOUS)
        route = TransitousRoutes("test-agent", opener=opener).route(HOME, AIRPORT, arrive_by=DEADLINE)
        self.assertEqual(route["source"], "transitous")
        self.assertFalse(route["is_estimate"])
        self.assertEqual((route["departure"], route["arrival"]),
                         ("2026-12-13T08:31:00+01:00", "2026-12-13T09:19:00+01:00"))
        legs = route["legs"]
        # The change of platform inside Ostkreuz is not a leg of its own.
        self.assertEqual([item["mode"] for item in legs], ["walk", "transit", "transit", "walk"])
        self.assertEqual(legs[0]["origin"]["name"], "Alexanderplatz 1")
        self.assertEqual(legs[-1]["destination"]["name"], "Flughafen BER")
        self.assertEqual((legs[1]["line"], legs[1]["vehicle"], legs[1]["operator"]),
                         ("RE2", "regional_rail", "DB Regio"))
        self.assertIsNone(legs[1]["price"])
        self.assertEqual(legs[1]["geometry"], [[52.5215, 13.4112], [52.5031, 13.469]])
        url = opener.calls[0]["url"]
        self.assertIn("fromPlace=52.5216%2C13.4113", url)
        self.assertIn("time=2026-12-13T08%3A20%3A00Z", url)
        self.assertIn("arriveBy=true", url)
        self.assertIn("maxPostTransitTime=1800", url)
        self.assertIn("transitModes=TRAM%2CSUBWAY%2CBUS", url)
        # The coach would be faster, but it is not local transport.
        self.assertEqual((route["mode"], route["transfers"], route["walk_minutes"]), ("transit", 1, 16))

    def test_depart_after_weighs_arrival_changes_and_walking(self):
        after = datetime.datetime(2026, 12, 13, 8, 0, tzinfo=BERLIN)
        router = TransitousRoutes("test-agent", opener=answers(TRANSITOUS))
        # The direct bus arrives 21 minutes later than the trains, but without
        # a change and without the 16 minutes on foot.
        self.assertEqual(router.route(HOME, AIRPORT, depart_after=after)["arrival"], "2026-12-13T09:40:00+01:00")

    def test_options_are_the_local_ways_best_first_and_a_taxi(self):
        after = datetime.datetime(2026, 12, 13, 8, 0, tzinfo=BERLIN)
        options = TransitousRoutes("test-agent", opener=answers(TRANSITOUS)).options(
            HOME, AIRPORT, depart_after=after
        )
        self.assertEqual([option["mode"] for option in options], ["transit", "transit", "taxi"])
        self.assertEqual([option["transfers"] for option in options], [0, 1, 0])
        self.assertEqual(options[-1]["legs"][0]["price"]["amount"], 61.0)
        self.assertTrue(options[-1]["is_estimate"])

    def test_the_same_lines_are_offered_once(self):
        twice = {"itineraries": [TRANSITOUS["itineraries"][1], TRANSITOUS["itineraries"][1]]}
        options = TransitousRoutes("test-agent", opener=answers(twice)).options(HOME, AIRPORT, arrive_by=DEADLINE)
        self.assertEqual([option["mode"] for option in options], ["transit", "taxi"])

    def test_without_a_timetable_the_options_are_two_estimates(self):
        options = TransitousRoutes("test-agent", opener=answers({"itineraries": []})).options(
            HOME, AIRPORT, arrive_by=DEADLINE
        )
        self.assertEqual([(option["mode"], option["is_estimate"]) for option in options],
                         [("transit", True), ("taxi", True)])

    def test_nothing_found_or_no_answer_falls_back_to_a_marked_estimate(self):
        for value in ({"itineraries": []}, OSError("timeout"), {"itineraries": [{"broken": True}]}):
            with self.subTest(value=value):
                router = TransitousRoutes("test-agent", opener=answers(value))
                with self.assertLogs("planner.providers.local_routes", level="WARNING") if not isinstance(
                    value, dict
                ) or value["itineraries"] else self.assertNoLogs("planner.providers.local_routes", level="WARNING"):
                    route = router.route(HOME, AIRPORT, arrive_by=DEADLINE)
                self.assertTrue(route["is_estimate"])
                self.assertEqual(route["source"], "estimate")

    def test_taxi_is_never_asked_from_the_timetable(self):
        opener = answers(TRANSITOUS)
        route = TransitousRoutes("test-agent", opener=opener).route(HOME, AIRPORT, arrive_by=DEADLINE, mode="taxi")
        self.assertEqual(opener.calls, [])
        self.assertEqual(route["legs"][0]["mode"], "taxi")


HOTEL = {"latitude": 38.7103, "longitude": -9.1369, "label": "Hotel"}
CASTLE = {"latitude": 38.7139, "longitude": -9.1335, "label": "Castelo de São Jorge"}
LISBON = datetime.timezone.utc
TEN = datetime.datetime(2026, 12, 15, 10, 0, tzinfo=LISBON)


def walk(begins, ends):
    return itinerary(begins, ends, [
        leg("WALK", ("START", 38.7103, -9.1369), ("END", 38.7139, -9.1335), begins, ends),
    ])


def ride(begins, ends):
    stop, other = ("Rossio", 38.7110, -9.1380), ("Castelo", 38.7135, -9.1340)
    return itinerary(begins, ends, [
        leg("WALK", ("START", 38.7103, -9.1369), stop, begins, begins),
        leg("BUS", stop, other, begins, ends, routeShortName="737"),
    ])


class ShortWayTests(SimpleTestCase):
    """The ways of a day at the destination: on foot, or on foot or by public transport."""

    def route(self, answer, mode="auto", **times):
        opener = answers(answer)
        times = times or {"arrive_by": TEN}
        return TransitousRoutes("test-agent", opener=opener).route(HOTEL, CASTLE, mode=mode, **times), opener

    def test_a_short_walk_is_taken_without_looking_at_the_timetable(self):
        route, opener = self.route({
            "direct": [walk("2026-12-15T09:45:00Z", "2026-12-15T10:00:00Z")],
            "itineraries": [ride("2026-12-15T09:50:00Z", "2026-12-15T09:56:00Z")],
        })
        self.assertEqual((route["mode"], route["duration_minutes"], route["walk_minutes"]), ("walk", 15, 15))
        self.assertEqual((route["is_estimate"], route["source"], route["transfers"]), (False, "transitous", 0))
        self.assertEqual((route["legs"][0]["origin"]["name"], route["legs"][0]["destination"]["name"]),
                         ("Hotel", "Castelo de São Jorge"))
        url = opener.calls[0]["url"]
        self.assertIn("directModes=WALK", url)
        self.assertIn("maxDirectTime=5400", url)
        self.assertEqual(len(opener.calls), 1)

    def test_a_long_walk_loses_against_a_much_faster_ride(self):
        route, _ = self.route({
            "direct": [walk("2026-12-15T09:15:00Z", "2026-12-15T10:00:00Z")],
            "itineraries": [ride("2026-12-15T09:40:00Z", "2026-12-15T09:55:00Z")],
        })
        self.assertEqual((route["mode"], route["duration_minutes"]), ("transit", 15))
        self.assertEqual(route["legs"][-1]["line"], "737")

    def test_a_long_walk_wins_if_the_ride_saves_almost_nothing(self):
        route, _ = self.route({
            "direct": [walk("2026-12-15T09:35:00Z", "2026-12-15T10:00:00Z")],
            "itineraries": [ride("2026-12-15T09:38:00Z", "2026-12-15T09:59:00Z")],
        })
        self.assertEqual((route["mode"], route["duration_minutes"]), ("walk", 25))

    def test_a_ride_that_misses_the_time_does_not_count(self):
        route, _ = self.route({
            "direct": [walk("2026-12-15T09:15:00Z", "2026-12-15T10:00:00Z")],
            "itineraries": [ride("2026-12-15T09:50:00Z", "2026-12-15T10:05:00Z")],
        })
        self.assertEqual(route["mode"], "walk")

    def test_walk_never_rides(self):
        route, _ = self.route({
            "direct": [walk("2026-12-15T09:15:00Z", "2026-12-15T10:00:00Z")],
            "itineraries": [ride("2026-12-15T09:40:00Z", "2026-12-15T09:55:00Z")],
        }, mode="walk")
        self.assertEqual((route["mode"], route["duration_minutes"]), ("walk", 45))

    def test_no_walk_in_the_answer_takes_the_ride(self):
        route, _ = self.route({"direct": [], "itineraries": [ride("2026-12-15T09:40:00Z", "2026-12-15T09:55:00Z")]})
        self.assertEqual(route["mode"], "transit")

    def test_depart_after_counts_forward(self):
        route, opener = self.route(
            {"direct": [walk("2026-12-15T10:00:00Z", "2026-12-15T10:12:00Z")], "itineraries": []},
            depart_after=TEN,
        )
        self.assertEqual((route["departure"], route["arrival"]),
                         # The helper's stops lie in the zone Europe/Berlin.
                         ("2026-12-15T11:00:00+01:00", "2026-12-15T11:12:00+01:00"))
        self.assertIn("arriveBy=false", opener.calls[0]["url"])

    def test_without_an_answer_the_way_is_a_marked_estimate(self):
        with self.assertLogs("planner.providers.local_routes", level="WARNING"):
            near, _ = self.route(OSError("timeout"))
        # About 500 m as the crow flies: a walk.
        self.assertEqual((near["mode"], near["is_estimate"], near["source"]), ("walk", True, "estimate"))
        self.assertEqual(near["arrival"], TEN.isoformat())
        far = EstimateRoutes().route(HOME, AIRPORT, arrive_by=DEADLINE, mode="auto")
        self.assertEqual((far["mode"], far["is_estimate"]), ("transit", True))
        strolled = EstimateRoutes().route(HOME, AIRPORT, arrive_by=DEADLINE, mode="walk")
        # About 18 km times 1.3 at 4.5 km/h: more than five hours.
        self.assertEqual(strolled["mode"], "walk")
        self.assertGreater(strolled["duration_minutes"], 300)


class WalkAmongTheWaysTests(SimpleTestCase):
    """A hotel next to the airport: nobody needs a bus or a taxi for a ten-minute walk."""

    TERMINAL = {"latitude": 48.3538, "longitude": 11.7861, "label": "Munich Airport"}
    HOTEL_NEARBY = {"latitude": 48.3520, "longitude": 11.7790, "label": "Hotel am Flughafen"}
    LANDED = datetime.datetime(2026, 12, 7, 14, 40, tzinfo=BERLIN)

    def options(self, answer, origin=None, destination=None):
        router = TransitousRoutes("test-agent", opener=answers(answer))
        return router.options(origin or self.TERMINAL, destination or self.HOTEL_NEARBY, depart_after=self.LANDED)

    def test_a_short_walk_is_offered_and_planned_when_there_is_no_connection(self):
        options = self.options({
            "direct": [walk("2026-12-07T13:40:00Z", "2026-12-07T13:52:00Z")], "itineraries": [],
        })
        # No estimate "by public transport" next to a real walk.
        self.assertEqual([(option["mode"], option["is_estimate"]) for option in options],
                         [("walk", False), ("taxi", True)])
        chosen = default_option(options)
        self.assertEqual((chosen["mode"], chosen["duration_minutes"]), ("walk", 12))

    def test_a_short_walk_wins_over_a_ride(self):
        options = self.options({
            "direct": [walk("2026-12-07T13:40:00Z", "2026-12-07T13:55:00Z")],
            "itineraries": [ride("2026-12-07T13:45:00Z", "2026-12-07T13:50:00Z")],
        })
        self.assertEqual([option["mode"] for option in options], ["transit", "walk", "taxi"])
        self.assertEqual(default_option(options)["mode"], "walk")

    def test_a_longer_walk_is_offered_but_the_ride_is_planned(self):
        options = self.options({
            "direct": [walk("2026-12-07T13:40:00Z", "2026-12-07T14:08:00Z")],
            "itineraries": [ride("2026-12-07T13:45:00Z", "2026-12-07T13:55:00Z")],
        })
        self.assertEqual([option["mode"] for option in options], ["transit", "walk", "taxi"])
        self.assertEqual(default_option(options)["mode"], "transit")

    def test_a_walk_of_more_than_half_an_hour_is_not_offered(self):
        options = self.options({
            "direct": [walk("2026-12-07T13:40:00Z", "2026-12-07T14:25:00Z")],
            "itineraries": [ride("2026-12-07T13:45:00Z", "2026-12-07T13:55:00Z")],
        })
        self.assertEqual([option["mode"] for option in options], ["transit", "taxi"])

    def test_without_an_answer_the_distance_decides(self):
        with self.assertLogs("planner.providers.local_routes", level="WARNING"):
            options = self.options(OSError("timeout"))
        # About 560 m as the crow flies: an estimated walk, and no guessed bus.
        self.assertEqual([(option["mode"], option["is_estimate"]) for option in options],
                         [("walk", True), ("taxi", True)])
        self.assertEqual(default_option(options)["mode"], "walk")

    def test_a_taxi_is_never_the_way_nobody_asked_for(self):
        for options in (
            EstimateRoutes().options(HOME, AIRPORT, arrive_by=DEADLINE),
            EstimateRoutes().options(self.TERMINAL, self.HOTEL_NEARBY, depart_after=self.LANDED),
        ):
            self.assertNotEqual(default_option(options)["mode"], "taxi")

    def test_the_estimate_offers_a_walk_only_when_it_is_short(self):
        far = EstimateRoutes().options(HOME, AIRPORT, arrive_by=DEADLINE)
        self.assertEqual([option["mode"] for option in far], ["transit", "taxi"])
        near = EstimateRoutes().options(self.TERMINAL, self.HOTEL_NEARBY, depart_after=self.LANDED)
        self.assertEqual([option["mode"] for option in near], ["transit", "walk", "taxi"])
        self.assertEqual(default_option(near)["mode"], "walk")


class PolylineTests(SimpleTestCase):
    def test_decodes_the_reference_example(self):
        points = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        self.assertEqual([(round(a, 3), round(b, 3)) for a, b in points],
                         [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)])

    def test_empty_text_has_no_points(self):
        self.assertEqual(decode_polyline(""), [])


class EndpointTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()

    def test_geocode(self):
        response = self.client.post("/geocode", {"query": "Florastraße 10, Berlin"}, format="json")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["results"][0]["source"], "dummy")
        self.assertIsNone(body["error"])

    def test_geocode_without_a_match(self):
        body = self.client.post("/geocode", {"query": "Hauptstraße 1"}, format="json").json()
        self.assertEqual((body["status"], body["results"]), ("no_results", []))

    def test_geocode_needs_a_query(self):
        response = self.client.post("/geocode", {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "validation_error")

    def test_local_route_keeps_the_offset_of_the_request(self):
        response = self.client.post("/local-route", {
            "origin": HOME, "destination": AIRPORT, "arrive_by": "2026-12-13T09:20:00+01:00",
        }, format="json")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["route"]["arrival"], "2026-12-13T09:20:00+01:00")
        self.assertTrue(body["route"]["is_estimate"])
        self.assertEqual([option["mode"] for option in body["options"]], ["transit", "taxi"])
        self.assertEqual(body["route"], body["options"][0])

    def test_local_route_by_car_is_not_among_the_options(self):
        body = self.client.post("/local-route", {
            "origin": HOME, "destination": AIRPORT, "arrive_by": "2026-12-13T09:20:00+01:00", "mode": "car",
        }, format="json").json()
        self.assertEqual(body["route"]["mode"], "car")
        self.assertEqual([option["mode"] for option in body["options"]], ["transit", "taxi"])

    def test_a_short_way_has_one_answer_and_no_choice(self):
        body = self.client.post("/local-route", {
            "origin": HOTEL, "destination": CASTLE, "arrive_by": "2026-12-15T10:00:00+00:00", "mode": "auto",
        }, format="json").json()
        self.assertEqual((body["status"], body["route"]["mode"]), ("ok", "walk"))
        self.assertEqual(body["options"], [body["route"]])
        self.assertEqual(body["route"]["arrival"], "2026-12-15T10:00:00+00:00")

    def test_next_to_the_airport_the_walk_is_planned_and_the_taxi_only_offered(self):
        body = self.client.post("/local-route", {
            "origin": {"latitude": 48.3538, "longitude": 11.7861, "label": "Munich Airport"},
            "destination": {"latitude": 48.3520, "longitude": 11.7790, "label": "Hotel am Flughafen"},
            "depart_after": "2026-12-07T14:40:00+01:00",
        }, format="json").json()
        self.assertEqual(body["route"]["mode"], "walk")
        self.assertEqual([option["mode"] for option in body["options"]], ["transit", "walk", "taxi"])
        # Asked for by name, the taxi is the route.
        taxi = self.client.post("/local-route", {
            "origin": {"latitude": 48.3538, "longitude": 11.7861, "label": "Munich Airport"},
            "destination": {"latitude": 48.3520, "longitude": 11.7790, "label": "Hotel am Flughafen"},
            "depart_after": "2026-12-07T14:40:00+01:00", "mode": "taxi",
        }, format="json").json()
        self.assertEqual(taxi["route"]["mode"], "taxi")

    def test_an_unknown_means_of_transport_is_rejected(self):
        response = self.client.post("/local-route", {
            "origin": HOTEL, "destination": CASTLE, "arrive_by": "2026-12-15T10:00:00+00:00", "mode": "bike",
        }, format="json")
        self.assertEqual(response.status_code, 400)

    def test_an_airport_is_routed_to_its_terminal(self):
        body = self.client.post("/local-route", {
            "origin": HOME, "destination": {**AIRPORT, "code": "BER"},
            "arrive_by": "2026-12-13T09:20:00+01:00",
        }, format="json").json()
        end = body["route"]["legs"][-1]["destination"]
        self.assertEqual((end["name"], end["latitude"], end["longitude"]), ("Flughafen BER", 52.3647, 13.5096))

    def test_local_route_needs_exactly_one_time(self):
        for times in ({}, {"arrive_by": "2026-12-13T09:20:00+01:00", "depart_after": "2026-12-13T09:20:00+01:00"}):
            with self.subTest(times=times):
                response = self.client.post(
                    "/local-route", {"origin": HOME, "destination": AIRPORT, **times}, format="json"
                )
                self.assertEqual(response.status_code, 400)

    def test_local_route_rejects_bad_coordinates(self):
        response = self.client.post("/local-route", {
            "origin": {"latitude": 120, "longitude": 13}, "destination": AIRPORT,
            "arrive_by": "2026-12-13T09:20:00+01:00",
        }, format="json")
        self.assertEqual(response.status_code, 400)


class RegistryTests(SimpleTestCase):
    def test_choices(self):
        with override_settings(GEOCODER="photon", LOCAL_ROUTES="transitous"):
            self.assertIsInstance(get_geocoder(), PhotonGeocoder)
            self.assertIsInstance(get_local_routes(), TransitousRoutes)
        self.assertIsInstance(get_geocoder(), DummyGeocoder)
        self.assertIsInstance(get_local_routes(), EstimateRoutes)
