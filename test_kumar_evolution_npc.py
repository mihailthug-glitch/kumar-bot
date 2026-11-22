"""Жители города: расписание, роли, реплики, видимость по уровню."""
import unittest

import kumar_evolution as E
import kumar_evolution_npc as N


class NpcTests(unittest.TestCase):
    def test_every_npc_is_defined_with_valid_buildings(self):
        self.assertGreaterEqual(len(N.NPCS), 8)
        for n in N.NPCS:
            self.assertIn(n["home"], E.CATALOG, n["id"])
            self.assertIn(n["work"], E.CATALOG, n["id"])
            for _, _, loc in n["schedule"]:
                self.assertTrue(loc in ("home", "work") or loc in E.CATALOG, (n["id"], loc))

    def test_schedule_covers_every_hour_exactly_once(self):
        for n in N.NPCS:
            for h in range(24):
                hits = [loc for s, e, loc in n["schedule"] if N._in_range(h, s, e)]
                self.assertEqual(len(hits), 1, (n["id"], h, hits))

    def test_location_follows_schedule(self):
        stepan = next(n for n in N.NPCS if n["id"] == "stepan")
        self.assertEqual(N.location_at(stepan, 10), "bank")       # работа
        self.assertEqual(N.location_at(stepan, 2), "house")       # ночью дома
        self.assertEqual(N.location_at(stepan, 19), "park")

    def test_night_wraps_past_midnight(self):
        vasya = next(n for n in N.NPCS if n["id"] == "vasya")
        self.assertEqual(N.location_at(vasya, 23), "house")
        self.assertEqual(N.location_at(vasya, 4), "house")
        self.assertEqual(N.location_at(vasya, 6), "bakery")

    def test_phases_cover_the_day(self):
        self.assertEqual(N.phase_of(7), "morning")
        self.assertEqual(N.phase_of(13), "day")
        self.assertEqual(N.phase_of(19), "evening")
        self.assertEqual(N.phase_of(2), "night")
        self.assertEqual(N.phase_of(26), "night")          # 26 часов = 2 ночи

    def test_each_phase_has_lines(self):
        for n in N.NPCS:
            for ph in N.PHASES:
                self.assertTrue(n["lines"][ph], (n["id"], ph))

    def test_visibility_grows_with_city_level(self):
        counts = [len(N.visible_ids(lvl)) for lvl in range(0, E.MAX_LEVEL + 1)]
        self.assertEqual(counts[0], 0)
        self.assertEqual(counts, sorted(counts))            # больше уровень — больше жителей
        self.assertLess(counts[1], counts[-1])

    def test_dialogue_depends_on_phase_and_city_level(self):
        lena = next(n for n in N.NPCS if n["id"] == "lena")
        day_lines = set(N.dialogue(lena, 12, 0, t) for t in range(5))
        self.assertTrue(set(lena["lines"]["day"]) <= day_lines)
        high = set(N.dialogue(lena, 12, E.MAX_LEVEL, t) for t in range(20))
        self.assertTrue(any("Легендарный" in line for line in high))

    def test_catalog_is_json_safe_and_has_no_secrets(self):
        import json
        data = N.catalog()
        json.dumps(data)
        self.assertEqual(len(data), len(N.NPCS))
        self.assertNotIn("min_level_secret", data[0])


if __name__ == "__main__":
    unittest.main()
