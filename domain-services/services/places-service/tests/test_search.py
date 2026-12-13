"""Tests for the place search. No network: the sources answer with recorded data."""

from __future__ import annotations

import asyncio
import unittest

from tests.helpers import LISBON, FakeTransport

from config import Settings
from places.request import RequestInvalid, parse_request
from places.sample import SampleSearch
from places.search import PlaceSearch, handle_search
from sources.osm import OsmSource
from sources.photon import PhotonSource
from sources.wikimedia import WikidataSource, WikipediaSource


def make(transport, **options) -> PlaceSearch:
    return PlaceSearch(
        PhotonSource("test-agent", transport=transport), OsmSource("test-agent", transport=transport),
        WikidataSource("test-agent", transport=transport), WikipediaSource("test-agent", transport=transport),
        **options,
    )


def run(search, **body) -> dict:
    return asyncio.run(search.search(parse_request({"center": LISBON, **body})))


class RequestTests(unittest.TestCase):
    def test_defaults(self):
        request = parse_request({"kind": "sights", "center": LISBON})
        self.assertEqual((request.radius_km, request.limit, request.language, request.cuisine), (3.0, 8, "de", None))
        self.assertEqual(parse_request({"kind": "restaurants", "center": LISBON}).radius_km, 1.0)

    def test_every_wrong_field_is_named(self):
        with self.assertRaises(RequestInvalid) as caught:
            parse_request({"kind": "hotels", "center": {"latitude": 95, "longitude": 0}, "radius_km": 0,
                           "limit": 99, "language": "pt", "cuisine": 7})
        self.assertEqual(set(caught.exception.fields), {"kind", "center", "radius_km", "limit", "language", "cuisine"})
        with self.assertRaises(RequestInvalid):
            parse_request([])
        with self.assertRaises(RequestInvalid):
            parse_request({"kind": "sights", "center": {"latitude": True, "longitude": 1}})


class SightTests(unittest.TestCase):
    def test_the_best_known_first_with_text_and_picture(self):
        transport = FakeTransport()
        answer = run(make(transport), kind="sights")
        self.assertEqual(answer["status"], "success")
        self.assertEqual(answer["errors"], [])
        # Ordered by the number of Wikipedia editions; the unknown viewpoint comes last.
        self.assertEqual([(place["name"], place["popularity"]) for place in answer["places"]], [
            ("Castelo de São Jorge", 30), ("Arco da Rua Augusta", 17), ("Fado Museum", 8),
            ("Miradouro ohne Artikel", None),
        ])
        castle = answer["places"][0]
        self.assertEqual(castle["id"], "osm-W102")
        self.assertEqual(castle["kind"], "sight")
        self.assertEqual(castle["description"], "Das Castelo de São Jorge ist eine Festungsanlage.")
        self.assertEqual(castle["image_url"], "https://upload.wikimedia.org/castelo.jpg")
        self.assertEqual(castle["wikipedia_url"], "https://de.wikipedia.org/wiki/Castelo_de_S%C3%A3o_Jorge")
        self.assertEqual((castle["fee"], castle["opening_hours"]), (True, "Mo-Su 09:00-21:00"))
        self.assertEqual(castle["sources"], ["openstreetmap", "wikidata", "wikipedia"])
        self.assertTrue(400 < castle["distance_m"] < 600)
        # A title Wikipedia answers under another name still finds its place.
        self.assertEqual(answer["places"][1]["description"], "Der Arco da Rua Augusta ist ein Triumphbogen.")
        # No German article: the English one, with the entrance price from OpenStreetMap.
        museum = answer["places"][2]
        self.assertEqual(museum["wikipedia_url"], "https://en.wikipedia.org/wiki/Fado_Museum")
        self.assertEqual((museum["category"], museum["charge"]), ("museum", "5 EUR"))
        # Nobody wrote about the viewpoint: it has what OpenStreetMap knows.
        self.assertEqual(answer["places"][3]["sources"], ["openstreetmap"])
        self.assertIsNone(answer["places"][3]["description"])
        self.assertEqual(transport.agent, "test-agent")

    def test_text_is_only_fetched_for_the_places_shown(self):
        transport = FakeTransport()
        answer = run(make(transport), kind="sights", limit=1)
        self.assertEqual([place["name"] for place in answer["places"]], ["Castelo de São Jorge"])
        self.assertEqual((transport.count("de.wikipedia"), transport.count("en.wikipedia")), (1, 0))

    def test_without_the_list_of_places_the_service_is_unavailable(self):
        answer = run(make(FakeTransport(down={"photon"})), kind="sights")
        self.assertEqual((answer["status"], answer["places"]), ("unavailable", []))
        self.assertEqual(answer["errors"][0]["source"], "photon")

    def test_a_failed_detail_source_gives_a_partial_result(self):
        answer = run(make(FakeTransport(down={"wikidata"})), kind="sights")
        self.assertEqual(answer["status"], "partial")
        self.assertEqual([error["source"] for error in answer["errors"]], ["wikidata"])
        # Without the measure of fame the places come nearest first.
        distances = [place["distance_m"] for place in answer["places"]]
        self.assertEqual(distances, sorted(distances))
        self.assertTrue(all(place["popularity"] is None for place in answer["places"]))

        answer = run(make(FakeTransport(down={"wikipedia"})), kind="sights")
        self.assertEqual(answer["status"], "partial")
        self.assertEqual(answer["places"][0]["description"], "Burg in Portugal")  # from Wikidata

        answer = run(make(FakeTransport(down={"openstreetmap"})), kind="sights")
        self.assertEqual(answer["status"], "partial")
        self.assertEqual(len(answer["places"]), 4)


class RestaurantTests(unittest.TestCase):
    def test_nearest_first_with_cuisine_and_contact(self):
        transport = FakeTransport()
        answer = run(make(transport), kind="restaurants")
        self.assertEqual(answer["status"], "success")
        self.assertEqual([place["name"] for place in answer["places"]], ["O Cadete", "la vita e bella", "Aqui há Peixe"])
        first, second, third = answer["places"]
        self.assertEqual((first["cuisine"], first["address"]), (["portuguese"], "Rua Augusta 12, Lisboa"))
        self.assertEqual((second["cuisine"], second["website"]), (["italian", "pizza"], "https://example.org/vita"))
        self.assertEqual((third["opening_hours"], third["phone"], third["address"]),
                         ("Tu-Sa 12:00-22:30", "+351 910 161 444", "Rua da Trindade 18A, Lisboa"))
        self.assertIsNone(third["popularity"])
        # Restaurants need neither Wikidata nor Wikipedia.
        self.assertEqual((transport.count("wikidata"), transport.count("wikipedia")), (0, 0))

    def test_cuisine_filters_by_tag_or_name(self):
        self.assertEqual([p["name"] for p in run(make(FakeTransport()), kind="restaurants", cuisine="Pizza")["places"]],
                         ["la vita e bella"])
        self.assertEqual([p["name"] for p in run(make(FakeTransport()), kind="restaurants", cuisine="peixe")["places"]],
                         ["Aqui há Peixe"])
        self.assertEqual(run(make(FakeTransport()), kind="restaurants", cuisine="thai")["status"], "no_results")


class AccommodationTests(unittest.TestCase):
    def test_nearest_first_with_stars_and_contact_but_no_price(self):
        transport = FakeTransport()
        answer = run(make(transport), kind="accommodation")
        self.assertEqual(answer["status"], "success")
        self.assertEqual([place["name"] for place in answer["places"]],
                         ["Pestana Rua Augusta", "Lisbon Lounge Hostel", "Hotel do Chiado", "Artbeat Rooms"])
        pestana, hostel, chiado, rooms = answer["places"]
        self.assertTrue(all(place["kind"] == "accommodation" for place in answer["places"]))
        self.assertEqual([place["category"] for place in answer["places"]], ["hotel", "hostel", "hotel", "guest_house"])
        # "4S" (superior) counts as four stars; a text that is no number is no star rating.
        self.assertEqual((pestana["stars"], chiado["stars"], hostel["stars"], rooms["stars"]), (4.0, 4.0, None, None))
        self.assertEqual((pestana["website"], chiado["phone"]), ("https://example.org/pestana", "+351 213 256 100"))
        self.assertEqual(chiado["address"], "Rua Nova do Almada 114, Lisboa")
        # No source knows room prices: the answer has no price field at all.
        self.assertFalse(any("price" in key for place in answer["places"] for key in place))
        # Hotels and the other kinds are two requests, because each is cut at 50 places.
        self.assertEqual(transport.count("photon"), 2)
        self.assertEqual((transport.count("wikidata"), transport.count("wikipedia")), (0, 0))

    def test_one_kind_of_accommodation_is_one_request_for_that_kind(self):
        transport = FakeTransport()
        answer = run(make(transport), kind="accommodation", category="hotel")
        self.assertEqual([place["name"] for place in answer["places"]], ["Pestana Rua Augusta", "Hotel do Chiado"])
        photon = [query for url, query in transport.calls if "photon" in url]
        self.assertEqual([query["osm_tag"] for query in photon], [["tourism:hotel"]])
        # Asking for another kind is another answer, not the cached one.
        search = make(transport)
        self.assertEqual(len(run(search, kind="accommodation", category="hotel")["places"]), 2)
        self.assertEqual(run(search, kind="accommodation", category="apartment")["status"], "no_results")
        self.assertEqual(len(run(search, kind="accommodation")["places"]), 4)

    def test_an_unknown_kind_of_accommodation_is_invalid(self):
        with self.assertRaises(RequestInvalid) as raised:
            parse_request({"kind": "accommodation", "center": LISBON, "category": "castle"})
        self.assertEqual(list(raised.exception.fields), ["category"])
        # For sights and restaurants the field means nothing and is dropped.
        self.assertIsNone(parse_request({"kind": "sights", "center": LISBON, "category": "hotel"}).category)

    def test_stars_are_only_given_for_accommodation(self):
        self.assertTrue(all(place["stars"] is None for place in run(make(FakeTransport()), kind="restaurants")["places"]))

    def test_without_photon_the_service_is_unavailable(self):
        self.assertEqual(run(make(FakeTransport(down={"photon"})), kind="accommodation")["status"], "unavailable")

    def test_without_the_tags_the_list_is_partial(self):
        answer = run(make(FakeTransport(down={"openstreetmap"})), kind="accommodation")
        self.assertEqual(answer["status"], "partial")
        self.assertEqual(len(answer["places"]), 4)
        self.assertTrue(all(place["stars"] is None and place["website"] is None for place in answer["places"]))


class ContinuedSearchTests(unittest.TestCase):
    """ "Show me others": the same search, further down the list."""

    def test_offset_gives_the_places_after_those_already_shown(self):
        search = make(FakeTransport())
        first = run(search, kind="restaurants", limit=2)
        self.assertEqual([place["name"] for place in first["places"]], ["O Cadete", "la vita e bella"])
        self.assertEqual((first["total"], first["offset"], first["has_more"]), (3, 0, True))
        # The answer says how far around the centre it looked, also when nobody asked for a radius.
        self.assertEqual(first["radius_km"], 1.0)
        rest = run(search, kind="restaurants", limit=2, offset=2)
        self.assertEqual([place["name"] for place in rest["places"]], ["Aqui há Peixe"])
        self.assertEqual((rest["total"], rest["offset"], rest["has_more"]), (3, 2, False))
        # Past the end there is nothing, and that is not an error.
        self.assertEqual(run(search, kind="restaurants", limit=2, offset=4)["status"], "no_results")

    def test_the_next_page_does_not_ask_the_sources_again(self):
        transport = FakeTransport()
        search = make(transport)
        run(search, kind="accommodation", limit=2)
        asked = len(transport.calls)
        run(search, kind="accommodation", limit=2, offset=2)
        run(search, kind="accommodation", limit=2, exclude_ids=["osm-W302"])
        self.assertEqual(len(transport.calls), asked)
        # Another place or another kind is a new question to the sources.
        run(search, kind="accommodation", limit=2, category="hotel")
        self.assertGreater(len(transport.calls), asked)

    def test_excluded_places_do_not_come_back(self):
        answer = run(make(FakeTransport()), kind="accommodation", exclude_ids=["osm-W302", "osm-N303"])
        self.assertEqual([place["name"] for place in answer["places"]], ["Hotel do Chiado", "Artbeat Rooms"])
        self.assertEqual(answer["total"], 2)

    def test_a_minimum_of_stars_drops_places_without_stars_on_record(self):
        answer = run(make(FakeTransport()), kind="accommodation", min_stars=4)
        self.assertEqual([place["name"] for place in answer["places"]], ["Pestana Rua Augusta", "Hotel do Chiado"])
        self.assertEqual(run(make(FakeTransport()), kind="accommodation", min_stars=5)["status"], "no_results")
        # For sights and restaurants stars mean nothing: the wish is dropped, not an error.
        self.assertEqual(len(run(make(FakeTransport()), kind="restaurants", min_stars=4)["places"]), 3)

    def test_sights_get_their_text_for_the_page_that_is_shown(self):
        transport = FakeTransport()
        search = make(transport)
        first = run(search, kind="sights", limit=1)
        self.assertEqual([place["name"] for place in first["places"]], ["Castelo de São Jorge"])
        second = run(search, kind="sights", limit=1, offset=1)
        self.assertEqual([place["name"] for place in second["places"]], ["Arco da Rua Augusta"])
        self.assertEqual(second["places"][0]["description"], "Der Arco da Rua Augusta ist ein Triumphbogen.")
        self.assertEqual((second["total"], second["has_more"]), (4, True))

    def test_wrong_values_are_named(self):
        with self.assertRaises(RequestInvalid) as raised:
            parse_request({"kind": "accommodation", "center": LISBON, "offset": -1, "exclude_ids": "osm-N1",
                           "min_stars": 9})
        self.assertEqual(sorted(raised.exception.fields), ["exclude_ids", "min_stars", "offset"])

    def test_sample_places_can_be_paged_too(self):
        page = run(SampleSearch(), kind="accommodation", limit=2, offset=2)
        self.assertEqual([place["name"] for place in page["places"]], ["Pension Beispiel", "Beispiel-Apartments"])
        self.assertEqual((page["total"], page["has_more"]), (6, True))
        starred = run(SampleSearch(), kind="accommodation", min_stars=4)
        self.assertEqual([place["name"] for place in starred["places"]], ["Hotel Beispiel", "Grand Hotel Beispiel"])


class CacheTests(unittest.TestCase):
    def test_the_same_request_is_answered_from_memory(self):
        transport, now = FakeTransport(), [0.0]
        search = make(transport, cache_seconds=60, clock=lambda: now[0])
        first = run(search, kind="restaurants")
        calls = len(transport.calls)
        # A point a few metres away is the same request.
        again = asyncio.run(search.search(parse_request(
            {"kind": "restaurants", "center": {"latitude": 38.71034, "longitude": -9.13692}})))
        self.assertEqual((again, len(transport.calls)), (first, calls))
        now[0] = 61.0
        run(search, kind="restaurants")
        self.assertGreater(len(transport.calls), calls)

    def test_an_incomplete_answer_is_not_kept(self):
        transport = FakeTransport(down={"wikidata"})
        search = make(transport)
        self.assertEqual(run(search, kind="sights")["status"], "partial")
        transport.down.clear()
        self.assertEqual(run(search, kind="sights")["status"], "success")


class SampleTests(unittest.TestCase):
    def test_invented_places_are_marked_and_always_the_same(self):
        first = run(SampleSearch(), kind="sights", limit=3)
        self.assertEqual(first, run(SampleSearch(), kind="sights", limit=3))
        self.assertEqual([place["name"] for place in first["places"]],
                         ["Beispiel-Burg", "Beispiel-Museum", "Beispiel-Aussichtspunkt"])
        self.assertTrue(all(place["sources"] == ["sample"] for place in first["places"]))
        restaurants = run(SampleSearch(), kind="restaurants", cuisine="italian")
        self.assertEqual([place["name"] for place in restaurants["places"]], ["Trattoria Beispiel"])
        stays = run(SampleSearch(), kind="accommodation", limit=3)
        self.assertEqual([(place["name"], place["category"], place["stars"]) for place in stays["places"]],
                         [("Hotel Beispiel", "hotel", 4.0), ("Beispiel-Hostel", "hostel", None),
                          ("Pension Beispiel", "guest_house", 2.0)])
        self.assertTrue(all(place["kind"] == "accommodation" for place in stays["places"]))
        hotels = run(SampleSearch(), kind="accommodation", category="hotel")
        self.assertEqual([place["name"] for place in hotels["places"]],
                         ["Hotel Beispiel", "Grand Hotel Beispiel", "Hotel am Beispielplatz"])


class HandleSearchTests(unittest.TestCase):
    def test_bad_bodies_are_400(self):
        for body in (b"{", b"[]", b'{"kind": "sights"}'):
            status, payload = asyncio.run(handle_search(body, SampleSearch()))
            self.assertEqual((status, payload["status"]), (400, "invalid_request"))
        self.assertIn("center", asyncio.run(handle_search(b'{"kind": "sights"}', SampleSearch()))[1]["errors"][0]["fields"])

    def test_a_valid_body_is_200(self):
        status, payload = asyncio.run(handle_search(
            b'{"kind": "restaurants", "center": {"latitude": 52.52, "longitude": 13.405}, "limit": 2}', SampleSearch()))
        self.assertEqual((status, payload["status"], len(payload["places"])), (200, "success", 2))


class ConfigTests(unittest.TestCase):
    def test_nothing_is_required(self):
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {}, clear=True):
            settings = Settings.from_env()
        self.assertEqual((settings.source, settings.cache_seconds), ("live", 21600.0))
        with patch.dict(os.environ, {"PLACES_SOURCE": "nope"}, clear=True), self.assertRaises(RuntimeError):
            Settings.from_env()


if __name__ == "__main__":
    unittest.main()
