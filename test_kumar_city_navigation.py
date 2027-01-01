"""Regression tests for Kumar World city/interior navigation."""
from pathlib import Path
import re
import unittest


HTML = Path(__file__).with_name("kumar_app.html").read_text(encoding="utf-8")


class KumarCityNavigationTests(unittest.TestCase):
    def test_room_scene_does_not_cover_the_entire_app_viewport(self):
        match = re.search(r"\.kw-room-backdrop\s*\{([^}]*)\}", HTML)
        self.assertIsNotNone(match, "Kumar World interior container CSS must exist")
        rules = match.group(1)
        self.assertRegex(rules, r"position\s*:\s*relative")
        self.assertNotRegex(rules, r"position\s*:\s*fixed")
        self.assertNotRegex(rules, r"inset\s*:\s*0")

    def test_room_scene_stays_in_normal_page_flow(self):
        match = re.search(r"\.kw-room-backdrop\s*\{([^}]*)\}", HTML)
        self.assertIsNotNone(match)
        rules = match.group(1)
        self.assertRegex(rules, r"display\s*:\s*block")
        self.assertRegex(rules, r"padding\s*:")
        self.assertIn("data-world-room-close", HTML)

    def test_city_navigation_keeps_the_regular_app_shell(self):
        self.assertIn("$('#tabs').style.display=''", HTML)
        self.assertIn("district:viewDistrictHub", HTML)
        self.assertIn("const DISTRICT_TABS=['district','evo','world','city','live']", HTML)
        self.assertIn("if(d.tab==='evo')loadEvo()", HTML)
        self.assertIn("S.tab=d.tab", HTML)


if __name__ == "__main__":
    unittest.main()
