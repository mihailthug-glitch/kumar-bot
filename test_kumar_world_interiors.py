import unittest
import kumar_world_interiors as I

class PublicInteriorCatalogTests(unittest.TestCase):
    def test_supported_buildings_have_valid_layouts(self):
        for place in ("bank", "hospital", "police", "supermarket", "restaurant"):
            with self.subTest(place=place):
                room = I.get_public_interior(place)
                self.assertTrue(room["title"])
                self.assertGreaterEqual(room["capacity"], 2)
                self.assertGreater(len(room["furniture"]), 0)
                for item in room["furniture"]:
                    self.assertTrue(8 <= item["x"] <= 92)
                    self.assertTrue(8 <= item["y"] <= 92)

    def test_layout_is_returned_as_copy(self):
        a = I.get_public_interior("bank")
        a["furniture"].clear()
        self.assertGreater(len(I.get_public_interior("bank")["furniture"]), 0)

    def test_unknown_building_has_no_public_interior(self):
        with self.assertRaises(ValueError):
            I.get_public_interior("unknown")
