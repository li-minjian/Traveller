import unittest

from adapters.google_routes import polyline


class PolylineTests(unittest.TestCase):
    def test_decodes_the_example_from_the_google_documentation(self):
        points = polyline.decode("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        self.assertEqual(points, [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)])

    def test_cut_off_text_is_an_error(self):
        with self.assertRaises(ValueError):
            polyline.decode("_p~iF~ps|U_ulL")

    def test_long_lines_are_thinned_and_keep_both_ends(self):
        points = [(52.0 + i / 10000, 13.0) for i in range(2000)]
        thinned = polyline.thin(points, 500)
        self.assertEqual(len(thinned), 500)
        self.assertEqual((thinned[0], thinned[-1]), (points[0], points[-1]))
        self.assertEqual(polyline.thin(points[:10], 500), points[:10])

    def test_geometry_is_rounded_and_without_repeated_points(self):
        geometry = polyline.to_geometry([(52.12345678, 13.1), (52.12345678, 13.1), (52.2, 13.2)])
        self.assertEqual(geometry, [[52.123457, 13.1], [52.2, 13.2]])
