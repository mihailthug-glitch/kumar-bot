import unittest
from kumar_os_access_v4 import set_theme

class ThemeFixTests(unittest.TestCase):
    def test_free_theme_is_applied(self):
        econ = {"os_plan": "free", "os_role": "user"}
        self.assertEqual(set_theme(econ, "kumar_dark", 123), "kumar_dark")
        self.assertEqual(econ["os_theme"], "kumar_dark")

    def test_pro_theme_is_blocked_for_free_user(self):
        econ = {"os_plan": "free", "os_role": "user"}
        with self.assertRaises(PermissionError):
            set_theme(econ, "retro_terminal", 123)

    def test_pro_theme_is_allowed_for_pro_user(self):
        econ = {"os_plan": "pro", "os_role": "user"}
        self.assertEqual(set_theme(econ, "retro_terminal", 123), "retro_terminal")

if __name__ == "__main__":
    unittest.main()
