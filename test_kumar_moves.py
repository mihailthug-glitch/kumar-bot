import math
import random
import unittest

import kumar_moves as M
from kumar_tx import TxError


def econ(balance=1000):
    return {"balance": balance}


class CrashMathTests(unittest.TestCase):
    def test_crash_point_clamped_and_distribution(self):
        self.assertEqual(M.crash_point(0.0), 1.0)          # ~1% мгновенный краш
        self.assertEqual(M.crash_point(0.505), 2.0)        # P(>=2) = 0.99/2 ≈ 0.495
        self.assertLessEqual(M.crash_point(0.999999999), M.CRASH_CAP)

    def test_multiplier_monotonic_and_doubles_in_10s(self):
        self.assertEqual(M.crash_multiplier(0), 1.0)
        self.assertEqual(M.crash_multiplier(10), 2.0)
        vals = [M.crash_multiplier(t / 2) for t in range(0, 60)]
        self.assertEqual(vals, sorted(vals))


class CrashLifecycleTests(unittest.TestCase):
    NOW = 1_000_000.0

    def test_start_debits_balance_and_hides_crash_point(self):
        e = econ(1000)
        v = M.crash_start(e, self.NOW, 100, roll=0.5)
        self.assertEqual(e["balance"], 900)
        self.assertTrue(v["active"])
        self.assertNotIn("crash", v)                      # точка краша клиенту не уходит
        self.assertNotIn("crash", str(v))

    def test_cannot_start_second_round(self):
        e = econ(1000)
        M.crash_start(e, self.NOW, 100, roll=0.5)
        with self.assertRaises(M.MoveError):
            M.crash_start(e, self.NOW, 100, roll=0.5)
        self.assertEqual(e["balance"], 900)               # второй раз не списалось

    def test_cashout_before_crash_pays_and_records(self):
        e = econ(1000)
        M.crash_start(e, self.NOW, 100, roll=0.5)         # краш на 1.98
        with self.assertRaises(M.MoveError):
            M.crash_cashout(e, self.NOW + 5, "wrong-id")   # чужой id не принимаем
        rid = M.crash_view(e, self.NOW)["id"]
        v = M.crash_cashout(e, self.NOW + 2, rid)
        self.assertEqual(e["balance"], 900 + int(100 * M.crash_multiplier(2) + 1e-9))
        self.assertFalse(v["active"])
        self.assertTrue(v["last"]["won"])
        self.assertEqual(v["stats"]["wins"], 1)

    def test_crash_happens_on_time_and_cashout_fails(self):
        e = econ(1000)
        M.crash_start(e, self.NOW, 100, roll=0.5)         # точка 1.98 — примерно на 6.8 с
        rid = M.crash_view(e, self.NOW)["id"]
        with self.assertRaises(M.MoveError):
            M.crash_cashout(e, self.NOW + 60, rid)        # уже после краша
        self.assertEqual(e["balance"], 900)               # ставка сгорела
        v = M.crash_view(e, self.NOW + 60)
        self.assertFalse(v["active"])
        self.assertFalse(v["last"]["won"])
        self.assertEqual(v["stats"]["losses"], 1)

    def test_double_cashout_rejected(self):
        e = econ(1000)
        M.crash_start(e, self.NOW, 100, roll=0.9)
        rid = M.crash_view(e, self.NOW)["id"]
        M.crash_cashout(e, self.NOW + 1, rid)
        bal = e["balance"]
        with self.assertRaises(M.MoveError):
            M.crash_cashout(e, self.NOW + 1, rid)
        self.assertEqual(e["balance"], bal)

    def test_wrong_round_id_rejected(self):
        e = econ(1000)
        M.crash_start(e, self.NOW, 100, roll=0.9)
        with self.assertRaises(M.MoveError):
            M.crash_cashout(e, self.NOW + 1, "fake-id")

    def test_bet_limits_and_balance(self):
        e = econ(50)
        for bad in (0, -5, 10**9, "abc"):
            with self.assertRaises(M.MoveError):
                M.crash_start(e, self.NOW, bad, roll=0.5)
        with self.assertRaises(M.MoveError):
            M.crash_start(e, self.NOW, 100, roll=0.5)     # больше баланса
        self.assertEqual(e["balance"], 50)

    def test_history_capped_and_restored(self):
        e = econ(10**6)
        for i in range(25):
            M.crash_start(e, self.NOW + i * 100, 10, roll=0.0)   # всегда краш на 1.00
            M.crash_view(e, self.NOW + i * 100 + 50)
        v = M.crash_view(e, self.NOW + 99999)
        self.assertEqual(len(v["history"]), M.HISTORY_MAX)
        self.assertEqual(v["stats"]["games"], 25)


class MinesMathTests(unittest.TestCase):
    def test_multiplier_formula(self):
        # m=3, k=2: P = C(22,2)/C(25,2) = 231/300 = 0.77; множитель = 0.97/0.77 ≈ 1.25
        self.assertEqual(M.mines_mult(3, 2), 1.25)
        self.assertEqual(M.mines_mult(3, 0), 1.0)
        self.assertGreater(M.mines_mult(24, 1), 1.0)

    def test_multiplier_grows_with_safe_cells_and_mines(self):
        self.assertLess(M.mines_mult(5, 1), M.mines_mult(5, 2))
        self.assertLess(M.mines_mult(3, 4), M.mines_mult(10, 4))

    def test_k_above_safe_cells_rejected(self):
        with self.assertRaises(M.MoveError):
            M.mines_mult(20, 6)


class MinesLifecycleTests(unittest.TestCase):
    NOW = 2_000_000.0

    def start(self, e, count=3, bet=100, seed=1):
        return M.mines_start(e, self.NOW, bet, count, rng=random.Random(seed))

    def test_start_hides_mines_and_debits(self):
        e = econ(1000)
        v = self.start(e)
        self.assertEqual(e["balance"], 900)
        self.assertTrue(v["active"])
        self.assertNotIn("mines", v)
        self.assertNotIn("mines", str(v))

    def test_invalid_count_rejected(self):
        e = econ(1000)
        for bad in (0, 11, 13, 25, "x"):
            with self.assertRaises(M.MoveError):
                M.mines_start(e, self.NOW, 100, bad)
        self.assertEqual(e["balance"], 1000)

    def test_safe_open_then_cashout(self):
        e = econ(1000)
        v = self.start(e, count=1)
        rid = v["id"]
        mines = set(e["mines_round"]["mines"])
        safe = next(c for c in range(25) if c not in mines)
        v = M.mines_open(e, self.NOW, rid, safe)
        self.assertEqual(v["opened"], [safe])
        v = M.mines_cashout(e, self.NOW, rid)
        self.assertFalse(v["active"])
        self.assertTrue(v["last"]["won"])
        self.assertEqual(e["balance"], 1000 - 100 + int(100 * M.mines_mult(1, 1) + 1e-9))

    def test_repeat_open_rejected(self):
        e = econ(1000)
        v = self.start(e, count=1)
        rid = v["id"]
        mines = set(e["mines_round"]["mines"])
        safe = next(c for c in range(25) if c not in mines)
        M.mines_open(e, self.NOW, rid, safe)
        with self.assertRaises(M.MoveError):
            M.mines_open(e, self.NOW, rid, safe)

    def test_hitting_mine_loses_and_reveals_positions_after(self):
        e = econ(1000)
        v = self.start(e, count=5)
        rid = v["id"]
        mine = e["mines_round"]["mines"][0]
        v = M.mines_open(e, self.NOW, rid, mine)
        self.assertFalse(v["active"])
        self.assertFalse(v["last"]["won"])
        self.assertEqual(len(v["last"]["mines"]), 5)     # после раунда поле показываем
        self.assertEqual(e["balance"], 900)

    def test_cashout_requires_one_open(self):
        e = econ(1000)
        v = self.start(e)
        with self.assertRaises(M.MoveError):
            M.mines_cashout(e, self.NOW, v["id"])

    def test_cancel_refunds_only_before_first_open(self):
        e = econ(1000)
        v = self.start(e, count=2)
        v = M.mines_cancel(e, self.NOW, v["id"])
        self.assertEqual(e["balance"], 1000)
        self.assertFalse(v["active"])
        v = self.start(e, count=2, seed=4)
        mines = set(e["mines_round"]["mines"])
        safe = next(c for c in range(25) if c not in mines)
        M.mines_open(e, self.NOW, v["id"], safe)
        with self.assertRaises(M.MoveError):
            M.mines_cancel(e, self.NOW, v["id"])

    def test_all_safe_cells_auto_cashout(self):
        e = econ(10_000)
        v = self.start(e, count=24, bet=10)
        rid = v["id"]
        mines = set(e["mines_round"]["mines"])
        safe = [c for c in range(25) if c not in mines]
        for c in safe[:-1]:
            v = M.mines_open(e, self.NOW, rid, c)
        self.assertTrue(v["active"])
        v = M.mines_open(e, self.NOW, rid, safe[-1])
        self.assertFalse(v["active"])
        self.assertTrue(v["last"]["won"])
        self.assertEqual(v["stats"]["best_safe"], 1)

    def test_wrong_id_and_bad_cell_rejected(self):
        e = econ(1000)
        self.start(e)
        with self.assertRaises(M.MoveError):
            M.mines_open(e, self.NOW, "fake", 0)
        rid = e["mines_round"]["id"]
        for bad in (-1, 25, "x", None):
            with self.assertRaises(M.MoveError):
                M.mines_open(e, self.NOW, rid, bad)

    def test_state_survives_refresh(self):
        e = econ(1000)
        v = self.start(e)
        rid = v["id"]
        mines = set(e["mines_round"]["mines"])
        safe = next(c for c in range(25) if c not in mines)
        M.mines_open(e, self.NOW, rid, safe)
        again = M.mines_view(e, self.NOW)                # «обновили Mini App»
        self.assertEqual(again["opened"], [safe])
        self.assertEqual(again["id"], rid)

    def test_stats_and_history(self):
        e = econ(10_000)
        for i in range(3):
            v = M.mines_start(e, self.NOW, 10, 1, rng=random.Random(i))
            mines = set(e["mines_round"]["mines"])
            M.mines_open(e, self.NOW, v["id"], next(c for c in range(25) if c not in mines))
            M.mines_cashout(e, self.NOW, v["id"])
        v = M.mines_view(e, self.NOW)
        self.assertEqual(v["stats"]["games"], 3)
        self.assertEqual(v["stats"]["wins"], 3)
        self.assertEqual(len(v["history"]), 3)


class TxAtomicityTests(unittest.TestCase):
    def test_debit_failure_leaves_no_round(self):
        e = econ(5)
        with self.assertRaises(M.MoveError):
            M.mines_start(e, 1.0, 100, 3)
        self.assertIsNone(e.get("mines_round"))
        self.assertEqual(e["balance"], 5)


class AchievementTests(unittest.TestCase):
    NOW = 3_000_000.0

    def play_crash(self, e, roll, cashout_at=None):
        v = M.crash_start(e, self.NOW, 10, roll=roll)
        rid = v["id"]
        if cashout_at is None:
            M.crash_view(e, self.NOW + 999)   # краш по времени
        else:
            M.crash_cashout(e, self.NOW + cashout_at, rid)

    def done(self, e, aid):
        return next(a["done"] for a in M.achievements(e) if a["id"] == aid)

    def test_first_game_and_first_win(self):
        e = {"balance": 10_000}
        self.play_crash(e, 0.3)                          # проигрыш
        self.assertTrue(self.done(e, "first_game"))
        self.assertFalse(self.done(e, "first_win"))
        self.play_crash(e, 0.9, cashout_at=1)            # выигрыш
        self.assertTrue(self.done(e, "first_win"))

    def test_new_achievements_announced_once(self):
        e = {"balance": 10_000}
        self.play_crash(e, 0.9, cashout_at=1)
        first = M.new_achievements(e)
        self.assertIn("🎮 Первая игра", first)
        self.assertEqual(M.new_achievements(e), [])      # второй раз ничего

    def test_crash_x5_by_best_multiplier(self):
        e = {"balance": 10_000}
        # cashout на 10 секунд → ×2; нужен ×5 ≈ 23.2 секунды
        self.play_crash(e, 0.99, cashout_at=24)
        self.assertTrue(self.done(e, "crash_x5"))
        self.assertFalse(self.done(e, "crash_x10"))

    def test_games_progress_counts(self):
        e = {"balance": 10**9}
        for _ in range(10):
            self.play_crash(e, 0.3)
        a = next(x for x in M.achievements(e) if x["id"] == "games_10")
        self.assertTrue(a["done"])
        self.assertEqual(a["progress"], 10)

    def test_stats_summary_and_last_rows(self):
        e = {"balance": 10**9}
        self.play_crash(e, 0.3)
        self.play_crash(e, 0.9, cashout_at=1)
        st = M.stats_summary(e)
        self.assertEqual(st["games"], 2)
        self.assertEqual(st["wins"], 1)
        self.assertEqual(st["losses"], 1)
        self.assertEqual(len(st["last"]), 2)
        self.assertEqual(st["crash"]["best"], M.crash_multiplier(1))

    def test_mines_master_and_stats(self):
        e = {"balance": 10**9}
        M.mines_start(e, self.NOW, 10, 10, rng=random.Random(3))
        mines = set(e["mines_round"]["mines"])
        safe = [c for c in range(25) if c not in mines]
        rid = e["mines_round"]["id"]
        for c in safe[:10]:
            M.mines_open(e, self.NOW, rid, c)
        M.mines_cashout(e, self.NOW, rid)
        self.assertTrue(self.done(e, "mines_master"))
        self.assertEqual(M.stats_summary(e)["mines"]["best_safe"], 10)

    def test_empty_player_has_nothing(self):
        e = {"balance": 5}
        self.assertFalse(any(a["done"] for a in M.achievements(e)))
        self.assertEqual(M.stats_summary(e)["games"], 0)


class CrashDueTests(unittest.TestCase):
    def test_crash_due_matches_settlement_moment(self):
        e = {"balance": 1000}
        NOW = 500.0
        M.crash_start(e, NOW, 10, roll=0.9)           # крэш на ~×10
        rnd = e["crash_round"]
        due = M.crash_due(rnd)
        self.assertTrue(M.crash_view(e, due - 0.5)["active"])     # чуть раньше — ещё летит
        self.assertFalse(M.crash_view(e, due + 0.05)["active"])   # в момент — взорвалась
        self.assertFalse(M.crash_view(e, due + 0.05)["last"]["won"])


class CrashAutoCashoutTests(unittest.TestCase):
    NOW = 700.0

    def test_auto_pays_at_target_without_client(self):
        e = {"balance": 1000}
        M.crash_start(e, self.NOW, 100, roll=0.999, auto=2.0)   # крэш высоко, auto=2
        due = M.crash_due(e["crash_round"])
        self.assertAlmostEqual(due - self.NOW, math.log(2.0) / M.CRASH_RATE, places=3)
        v = M.crash_view(e, due + 0.01)                        # сервер сам закрыл раунд
        self.assertFalse(v["active"])
        self.assertTrue(v["last"]["won"])
        self.assertTrue(v["last"]["auto"])
        self.assertEqual(v["last"]["mult"], 2.0)
        self.assertEqual(e["balance"], 900 + 200)

    def test_auto_above_crash_is_a_loss(self):
        e = {"balance": 1000}
        M.crash_start(e, self.NOW, 100, roll=0.0, auto=5.0)    # краш на 1.00 < auto
        v = M.crash_view(e, self.NOW + 1)
        self.assertFalse(v["last"]["won"])
        self.assertEqual(e["balance"], 900)

    def test_manual_cashout_after_auto_is_rejected(self):
        e = {"balance": 1000}
        M.crash_start(e, self.NOW, 100, roll=0.999, auto=2.0)
        rid = e["crash_round"]["id"]
        with self.assertRaises(M.MoveError) as cm:
            M.crash_cashout(e, self.NOW + 30, rid)
        self.assertIn("Авто-вывод", str(cm.exception))
        self.assertEqual(e["balance"], 1100)                   # выплатили один раз: 1000-100+200

    def test_manual_cashout_before_auto_wins_manually(self):
        e = {"balance": 1000}
        M.crash_start(e, self.NOW, 100, roll=0.999, auto=10.0)
        rid = e["crash_round"]["id"]
        M.crash_cashout(e, self.NOW + 1, rid)
        self.assertFalse(e.get("crash_round"))
        self.assertFalse(e["crash_last"]["auto"])

    def test_auto_validation(self):
        e = {"balance": 1000}
        for bad in (1.0, 0.5, 101, "abc"):
            with self.assertRaises(M.MoveError):
                M.crash_start(e, self.NOW, 10, roll=0.5, auto=bad)
        self.assertEqual(e["balance"], 1000)                   # ничего не списано
        self.assertIsNone(e.get("crash_round"))

    def test_auto_off_by_default(self):
        e = {"balance": 1000}
        M.crash_start(e, self.NOW, 10, roll=0.5)
        self.assertIsNone(e["crash_round"]["auto"])


if __name__ == "__main__":
    unittest.main()
