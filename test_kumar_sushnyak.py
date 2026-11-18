import unittest
from kumar_sushnyak import percent_amount, mission_is_active


class SushnyakRulesTests(unittest.TestCase):
    def test_percent_amount(self):
        self.assertEqual(percent_amount(1000, 0.20), 200)
        self.assertEqual(percent_amount(1, 0.04), 1)
        self.assertEqual(percent_amount(0, 0.20), 0)
        self.assertEqual(percent_amount(-50, 0.20), 0)

    def test_mission_is_active(self):
        self.assertTrue(mission_is_active({"status": "walking"}))
        self.assertTrue(mission_is_active({"status": "athletes_attack"}))
        self.assertFalse(mission_is_active({"status": "done"}))
        self.assertFalse(mission_is_active(None))


if __name__ == "__main__":
    unittest.main()
