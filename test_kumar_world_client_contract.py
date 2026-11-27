"""Контракт снимка мира для клиента (этап 8): поля, которые читает интерфейс.
Не требует aiohttp: проверяет модули напрямую."""
import unittest
import kumar_world as KW
import kumar_world_jobs as KWJ


class ClientContractTests(unittest.TestCase):
    def test_players_carry_uid_for_names_and_avatars(self):
        root = {}
        places = {"park": {"level": 1}, "bank": {"level": 1}}
        KW.ensure_char(root, 1, places, 1000.0)
        KW.ensure_char(root, 2, places, 1000.0)
        KW.move(root, 2, "bank", places, 1000.0 + 10, {"park": "Парк", "bank": "Банк"})
        snap = KW.view(root, places, {"park": "Парк", "bank": "Банк"}, 1, 1020.0, lambda u: f"id{u}")
        self.assertEqual([p["uid"] for p in snap["players"]], [2])
        self.assertEqual(snap["players"][0]["name"], "id2")

    def test_jobs_expose_timers_for_ui(self):
        root = {}
        KWJ.issue_tasks(root, 5, 1000.0)
        view = KWJ.view(root, 5, 1000.0)
        self.assertTrue(view["tasks"])
        for t in view["tasks"]:
            self.assertGreater(t["expires_in"], 0)
            self.assertGreaterEqual(t["wait_left"], 0)
            self.assertLessEqual(t["expires_in"], KWJ.TASK_TTL)
        self.assertEqual(view["daily_cap"], KWJ.DAILY_CAP)


if __name__ == "__main__":
    unittest.main()
