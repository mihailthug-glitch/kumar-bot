"""Карта Кумаргорода: после перерисовки экрана canvas не должен вылезать за свой контейнер."""
import re
import unittest


class CityMapMountTests(unittest.TestCase):
    def setUp(self):
        self.js = open("kumar_city_map.js", encoding="utf-8").read()
        self.html = open("kumar_app.html", encoding="utf-8").read()

    def test_host_is_positioned_on_every_mount(self):
        mount = self.js[self.js.index("function mount(d)"):self.js.index("function resize()")]
        pos = mount.index("host.style.position='relative'")
        first_branch = mount.index("if(!cv){")
        # position:relative выставляется до ветки создания canvas, то есть при каждом mount, а не только в первый раз
        self.assertLess(pos, first_branch)

    def test_resize_observer_follows_the_new_host(self):
        mount = self.js[self.js.index("function mount(d)"):self.js.index("function resize()")]
        self.assertRegex(mount, r"ro\.disconnect\(\);ro\.observe\(host\)")

    def test_evo_map_container_is_positioned_in_markup(self):
        m = re.search(r'<div id="city-map" style="([^"]*)"></div>', self.html)
        self.assertIn("position:relative", m.group(1))


if __name__ == "__main__":
    unittest.main()
