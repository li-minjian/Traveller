import unittest
import urllib.parse

from components.geocoding import DummyGeocoder, GeocodeQuery, GeocodeResult, GeocodingUnavailable, PhotonGeocoder
from components.testing import answers

PHOTON = {"features": [
    {"geometry": {"coordinates": [13.4112804, 52.5215661]},
     "properties": {"name": "Alexanderplatz", "street": "Dircksenstraße", "housenumber": "2",
                    "postcode": "10179", "city": "Berlin", "country": "Deutschland"}},
    {"geometry": None, "properties": {}},
]}


class QueryTests(unittest.TestCase):
    def test_empty_text_is_rejected(self):
        with self.assertRaises(ValueError):
            GeocodeQuery("  ")


class PhotonTests(unittest.TestCase):
    def test_typed_results_and_bias_towards_the_city(self):
        opener = answers(PHOTON)
        results = PhotonGeocoder("test-agent", opener=opener).search(GeocodeQuery("Alexanderplatz", near="Berlin"))
        self.assertEqual(results, [GeocodeResult(
            "Alexanderplatz, Dircksenstraße 2, 10179 Berlin, Deutschland", 52.521566, 13.41128, "photon",
        )])
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(opener.calls[0]["url"]).query)
        self.assertEqual((params["lat"], params["lon"]), (["52.52"], ["13.4"]))
        self.assertEqual(opener.calls[0]["headers"]["User-Agent"], "test-agent")

    def test_a_source_that_does_not_answer_is_unavailable_not_empty(self):
        for failure in (OSError("down"), {"no": "features"}):
            with self.subTest(failure=failure), self.assertRaises(GeocodingUnavailable):
                PhotonGeocoder("test", opener=answers(failure)).search(GeocodeQuery("x"))


class DummyTests(unittest.TestCase):
    def test_stable_point_near_a_known_city(self):
        first = DummyGeocoder().search(GeocodeQuery("Rua Augusta 100, Lissabon"))
        self.assertEqual(first, DummyGeocoder().search(GeocodeQuery("Rua Augusta 100, Lissabon")))
        self.assertAlmostEqual(first[0].latitude, 38.72, delta=0.05)
        self.assertEqual(first[0].to_dict()["source"], "dummy")

    def test_unknown_place_finds_nothing(self):
        self.assertEqual(DummyGeocoder().search(GeocodeQuery("Hauptstraße 1")), [])


if __name__ == "__main__":
    unittest.main()
