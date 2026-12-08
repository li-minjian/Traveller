import unittest

from components.geo import Point
from components.places import DummyPlaces, PlaceQuery, PlacesServiceClient, PlacesUnavailable
from components.testing import posts

LISBON = Point(38.7139, -9.1334)
HOTEL = {"id": "osm-N1", "kind": "accommodation", "name": "Hotel do Chiado", "stars": 4.0,
         "coordinates": {"latitude": 38.71, "longitude": -9.14}}


class QueryTests(unittest.TestCase):
    def test_unknown_kind_or_category_is_rejected(self):
        with self.assertRaises(ValueError):
            PlaceQuery("hotels", LISBON)
        with self.assertRaises(ValueError):
            PlaceQuery("accommodation", LISBON, category="castle")

    def test_body_sends_only_what_is_set(self):
        self.assertEqual(PlaceQuery("sights", LISBON).body(), {
            "kind": "sights", "center": {"latitude": 38.7139, "longitude": -9.1334},
            "limit": 6, "language": "de", "cuisine": None,
        })
        body = PlaceQuery("accommodation", LISBON, category="hotel", min_stars=3, offset=6,
                          exclude_ids=("a", "b"), radius_km=1.5).body()
        self.assertEqual((body["category"], body["min_stars"], body["offset"], body["exclude_ids"], body["radius_km"]),
                         ("hotel", 3, 6, ["a", "b"], 1.5))


class ServiceClientTests(unittest.TestCase):
    def test_reads_the_answer_of_the_places_service(self):
        opener = posts(200, {"status": "ok", "places": [HOTEL, {"no": "name"}], "total": 9, "offset": 0,
                             "has_more": True, "radius_km": 1.5})
        found = PlacesServiceClient("http://places:8000/", opener=opener).find(PlaceQuery("accommodation", LISBON))
        self.assertEqual(found.places, [HOTEL])
        self.assertEqual((found.total, found.has_more, found.radius_km, found.source), (9, True, 1.5, "places-service"))
        self.assertEqual(opener.calls[0]["url"], "http://places:8000/api/v1/place-searches/")

    def test_a_failing_service_is_unavailable_not_empty(self):
        for status, body in ((None, None), (500, None)):
            with self.subTest(status=status), self.assertRaises(PlacesUnavailable), \
                    self.assertLogs("components.places.client", level="WARNING"):
                PlacesServiceClient("http://places", opener=posts(status, body)).find(PlaceQuery("sights", LISBON))
        with self.assertRaises(PlacesUnavailable):
            PlacesServiceClient("http://places", opener=posts(200, {"status": "unavailable", "places": []})).find(
                PlaceQuery("sights", LISBON)
            )


class DemoTests(unittest.TestCase):
    def test_demo_places_are_marked_and_can_be_narrowed_and_paged(self):
        found = DummyPlaces().find(PlaceQuery("accommodation", LISBON, min_stars=3))
        self.assertEqual([place["name"] for place in found.places], ["Hotel Beispiel"])
        self.assertEqual(found.places[0]["sources"], ["dummy"])
        page = DummyPlaces().find(PlaceQuery("sights", LISBON, limit=2))
        self.assertEqual((len(page.places), page.total, page.has_more), (2, 3, True))
        rest = DummyPlaces().find(PlaceQuery("sights", LISBON, limit=2, offset=2))
        self.assertEqual((len(rest.places), rest.has_more), (1, False))
        others = DummyPlaces().find(PlaceQuery("sights", LISBON, exclude_ids=("dummy-sights-1",)))
        self.assertNotIn("dummy-sights-1", [place["id"] for place in others.places])


if __name__ == "__main__":
    unittest.main()
