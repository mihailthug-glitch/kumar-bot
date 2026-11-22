import re
import time
import unittest

from kumar_os_v4_state import ensure_v4_fields
from kumar_os_terminal import execute
from kumar_os_modules_v4 import APP_CATALOG, catalog_for, install


class DummyBot:
    def __init__(self):
        self.economy = {}

    def get_global_data(self):
        return {"economy": self.economy}

    def get_user_economy(self, uid, *_):
        return self.economy.setdefault(str(uid), {"balance": 1000, "os_plan": "free"})


class KumarOS43Tests(unittest.TestCase):
    def setUp(self):
        self.bot = DummyBot()
        self.uid = 42
        self.econ = self.bot.get_user_economy(self.uid)
        ensure_v4_fields(self.econ, now=time.time())

    def run_cmd(self, raw):
        return execute(self.bot, self.uid, raw)["output"]

    # --- mini-games and utilities ---------------------------------------
    def test_fortune_is_the_same_all_day_for_one_player(self):
        first = self.run_cmd("fortune")
        second = self.run_cmd("fortune")
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("🔮"))

    def test_dice_respects_sides(self):
        for _ in range(50):
            out = self.run_cmd("dice 20")
            value = int(re.search(r"выпало (\d+)", out).group(1))
            self.assertTrue(1 <= value <= 20)
        with self.assertRaises(ValueError):
            self.run_cmd("dice 1")
        with self.assertRaises(ValueError):
            self.run_cmd("dice abc")

    def test_coin_and_joke_and_8ball(self):
        self.assertIn(self.run_cmd("coin").split()[-1], ("Орёл", "Решка"))
        self.assertTrue(self.run_cmd("joke").startswith("😂"))
        self.assertTrue(self.run_cmd("8ball идти ли спать").startswith("🎱"))
        with self.assertRaises(ValueError):
            self.run_cmd("8ball")

    def test_rps_outcomes_are_consistent(self):
        for _ in range(30):
            out = self.run_cmd("rps камень")
            self.assertIn("Ты: камень", out)
            self.assertTrue(any(x in out for x in ("Ничья!", "Ты победил!", "Я победил!")))
        with self.assertRaises(ValueError):
            self.run_cmd("rps ящерица")

    def test_man_explains_commands_and_rejects_unknown(self):
        self.assertIn("decrypt", self.run_cmd("man decrypt"))
        with self.assertRaises(ValueError):
            self.run_cmd("man nonexistent")

    def test_help_is_grouped_and_lists_fun_commands(self):
        out = self.run_cmd("help")
        for section in ("ИНФО", "ЗАДАНИЯ И ВЗЛОМ", "МИНИ-ИГРЫ"):
            self.assertIn(section, out)
        for cmd in ("fortune", "dice", "rps", "man"):
            self.assertIn(cmd, out)

    def test_neofetch_and_top_work(self):
        self.assertIn("KUMAR OS 4.1", self.run_cmd("neofetch"))
        self.assertIn("ПРОЦЕСС", self.run_cmd("top"))

    def test_fun_commands_cost_no_battery_and_no_money(self):
        before_battery = self.econ["os_battery"]["level"]
        balance = self.econ["balance"]
        for cmd in ("fortune", "dice 6", "coin", "joke", "neofetch", "top"):
            self.run_cmd(cmd)
        self.assertAlmostEqual(self.econ["os_battery"]["level"], before_battery, delta=0.05)
        self.assertEqual(self.econ["balance"], balance)

    # --- honest store ---------------------------------------------------
    def test_every_catalog_app_has_a_plain_description(self):
        for app_id, meta in APP_CATALOG.items():
            self.assertTrue(meta.get("desc"), app_id)
            self.assertGreater(len(meta["desc"]), 20, app_id)

    def test_unfinished_app_cannot_be_bought(self):
        ok, msg = install(self.econ, "crypto_tracker")
        self.assertFalse(ok)
        self.assertIn("Скоро", msg)
        self.assertEqual(self.econ["balance"], 1000)
        row = next(r for r in catalog_for(self.econ) if r["id"] == "crypto_tracker")
        self.assertTrue(row["soon"])
        self.assertFalse(row["available"])

    def test_catalog_rows_include_category_labels(self):
        rows = catalog_for(self.econ)
        games = next(r for r in rows if r["id"] == "game_tools")
        self.assertEqual(games["category_label"], "Игры")


if __name__ == "__main__":
    unittest.main()
