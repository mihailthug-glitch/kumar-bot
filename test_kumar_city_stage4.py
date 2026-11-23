import unittest

import kumar_evolution as E
import kumar_city_life as CL
import kumar_notify as NTF

NOW = 40 * CL.DAY + 1000.0


def fresh():
    st = E.ensure_state({}, NOW)
    st["buildings"]["park"]["investors"] = {"777": 10}
    st["buildings"]["school"]["owner_id"] = "888"
    return st


class MayorRatingTests(unittest.TestCase):
    def test_mayor_row_is_a_participant_with_name(self):
        st = fresh()
        row = CL.mayor_row(st, NOW, lambda uid: f"player{uid}")
        self.assertIn(row["id"], {777, 888})
        self.assertEqual(row["name"], f"player{row['id']}")

    def test_no_mayor_row_without_participants(self):
        st = E.ensure_state({}, NOW)
        self.assertIsNone(CL.mayor_row(st, NOW, str))


class AchievementPrefsTests(unittest.TestCase):
    def test_achievement_category_respects_prefs(self):
        self.assertEqual(NTF.KIND_CATEGORY["achievement"], "achievements")
        self.assertTrue(NTF._allowed({}, "achievement"))
        self.assertFalse(NTF._allowed({"notify_prefs": {"achievements": False}}, "achievement"))
        self.assertTrue(NTF._allowed({"notify_prefs": {"achievements": True}}, "achievement"))


class SourceGuardTests(unittest.TestCase):
    """Проверки текста: bot.py и kumar_webapp.py нельзя импортировать в тестах (нет aiohttp)."""

    def read(self, name):
        with open(name, encoding="utf-8") as f:
            return f.read()

    def test_crash_wait_capped_at_20_seconds(self):
        src = self.read("kumar_webapp.py")
        self.assertIn("CRASH_WAIT_MAX = 20", src)
        self.assertIn("min(due + 0.05, CRASH_WAIT_MAX)", src)
        self.assertNotIn("min(due + 0.05, 25)", src)

    def test_graceful_stop_saves_on_shutdown(self):
        src = self.read("bot.py")
        self.assertIn("signal.SIGTERM", src)
        self.assertIn("save_memory_to_storage(force=True, reason=\"Остановка бота\")", src)
        self.assertIn("await _graceful_stop()", src)


if __name__ == "__main__":
    unittest.main()
