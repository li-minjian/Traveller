import unittest

from components import cities


class CityTests(unittest.TestCase):
    def test_names_aliases_and_codes_resolve_to_one_key(self):
        for name in ("Lissabon", "lisbon", "LIS", " Lisboa "):
            with self.subTest(name=name):
                self.assertEqual(cities.resolve_place(name), "lissabon")
        self.assertIsNone(cities.resolve_place("Atlantis"))

    def test_city_carries_zone_centre_and_airport(self):
        lisbon = cities.city("lisbon")
        self.assertEqual((lisbon.name, lisbon.timezone, lisbon.airport.code), ("Lissabon", "Europe/Lisbon", "LIS"))
        self.assertAlmostEqual(lisbon.centre.latitude, 38.72)

    def test_listing_has_every_city_once_with_country(self):
        listing = cities.place_listing()
        self.assertEqual(len(listing), len(cities.PLACES))
        cologne = next(place for place in listing if place["name"] == "Köln")
        self.assertEqual(cologne["country"], "Deutschland")
        self.assertIn("cologne", cologne["aliases"])

    def test_airports_near_starts_with_the_city_and_stays_in_the_radius(self):
        near = cities.airports_near("Köln", 80)
        self.assertEqual(near[0]["code"], "CGN")
        self.assertIn("DUS", [airport["code"] for airport in near])
        self.assertTrue(all(airport["distance_km"] <= 80 for airport in near))
        self.assertEqual(cities.airports_near("Atlantis", 500), [])

    def test_terminal_is_known_only_where_it_was_looked_up(self):
        self.assertEqual(cities.terminal("ber"), (52.3647, 13.5096))
        self.assertIsNone(cities.terminal("CDG"))
        self.assertIsNone(cities.terminal(None))


if __name__ == "__main__":
    unittest.main()
