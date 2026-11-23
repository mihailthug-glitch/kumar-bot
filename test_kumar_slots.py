import unittest
from collections import Counter

import kumar_slots as S


def econ(balance=10_000):
    return {"balance": balance}


class StripAndRtpTests(unittest.TestCase):
    def test_strips_match_declared_counts_and_are_stable(self):
        a = S.strips()
        self.assertEqual(a, S.strips())                       # детерминированно
        for reel in a:
            self.assertEqual(len(reel), S.REEL_LEN)
            self.assertEqual(dict(Counter(reel)), S.REEL_COUNTS)

    def test_exact_rtp_in_target_band(self):
        rtp = S.exact_rtp()
        self.assertGreater(rtp, 0.93)
        self.assertLess(rtp, 0.97)
        self.assertAlmostEqual(rtp, 0.9489, places=3)

    def test_probability_of_triple_seven_matches_strip(self):
        s = S.strips()
        hits = sum(1 for a in range(24) for b in range(24) for c in range(24)
                   if s[0][a] == s[1][b] == s[2][c] == "seven")
        self.assertEqual(hits, 1)                              # один раз из 24³


class EvaluateTests(unittest.TestCase):
    def test_triples_pay_table(self):
        for sym, mult in S.PAYTABLE.items():
            r = S.evaluate([sym, sym, sym], 10, False)
            self.assertEqual(r["kind"], "triple")
            self.assertEqual(r["payout"], 10 * mult)

    def test_pair_cherry(self):
        r = S.evaluate(["cherry", "cherry", "lemon"], 10, False)
        self.assertEqual(r["kind"], "pair")
        self.assertEqual(r["payout"], 10 * S.PAIR_CHERRY)

    def test_no_win(self):
        r = S.evaluate(["lemon", "grape", "bar"], 10, False)
        self.assertEqual((r["kind"], r["payout"]), ("lose", 0))

    def test_special_labels_and_flags(self):
        self.assertTrue(S.evaluate(["star"] * 3, 1, False)["golden"])
        self.assertTrue(S.evaluate(["seven"] * 3, 1, False)["jackpot"])
        self.assertIn("Golden", S.evaluate(["star"] * 3, 1, False)["label"])
        self.assertTrue(S.evaluate(["bonus"] * 3, 1, False)["bonus"])

    def test_near_miss_does_not_change_payout(self):
        near = S.evaluate(["seven", "seven", "lemon"], 10, False)
        plain = S.evaluate(["seven", "lemon", "grape"], 10, False)
        self.assertTrue(near["near_miss"])
        self.assertEqual(near["payout"], plain["payout"])      # подсветка не меняет результат

    def test_lucky_spin_doubles(self):
        r = S.evaluate(["bell"] * 3, 10, True)
        self.assertEqual(r["payout"], 10 * S.PAYTABLE["bell"] * 2)
        self.assertTrue(r["lucky"])


class SpinTests(unittest.TestCase):
    NOW = 1_000.0

    def test_triple_seven_pays_and_balance_moves_correctly(self):
        e = econ(1000)
        # позиции, где все три барабана на семёрке
        pos = [[i for i, x in enumerate(S.strips()[r]) if x == "seven"][0] for r in range(3)]
        out = S.spin(e, self.NOW, 100, "r1", picks=pos, lucky_roll=5)
        self.assertEqual(out["row"]["payout"], 100 * S.PAYTABLE["seven"])
        self.assertEqual(e["balance"], 1000 - 100 + 100 * S.PAYTABLE["seven"])

    def test_losing_spin_takes_stake(self):
        e = econ(1000)
        S.spin(e, self.NOW, 100, "r1", picks=[0, 0, 0], lucky_roll=5)
        # позиции 0 на всех барабанах могут быть любым символом; проверим только баланс по выплате
        row = e["slots"]["last"]
        self.assertEqual(e["balance"], 1000 - 100 + row["payout"])

    def test_duplicate_request_charged_once(self):
        e = econ(1000)
        S.spin(e, self.NOW, 100, "same", picks=[0, 1, 2], lucky_roll=5)
        bal = e["balance"]
        with self.assertRaises(S.SlotsError):
            S.spin(e, self.NOW, 100, "same", picks=[0, 1, 2], lucky_roll=5)
        self.assertEqual(e["balance"], bal)
        self.assertEqual(e["slots"]["games"], 1)

    def test_missing_request_id_rejected(self):
        e = econ(1000)
        with self.assertRaises(S.SlotsError):
            S.spin(e, self.NOW, 100, "")
        self.assertEqual(e["balance"], 1000)

    def test_bet_limits_and_balance_untouched_on_error(self):
        e = econ(50)
        for bad in (0, -5, 10**9, "x"):
            with self.assertRaises(S.SlotsError):
                S.spin(e, self.NOW, bad, f"b{bad}")
        with self.assertRaises(S.SlotsError):
            S.spin(e, self.NOW, 100, "big")
        self.assertEqual(e["balance"], 50)
        self.assertEqual(e.get("slots", {}).get("games", 0), 0)

    def test_bonus_triple_gives_free_spins_that_cost_and_pay_nothing(self):
        e = econ(1000)
        bonus_pos = [[i for i, x in enumerate(S.strips()[r]) if x == "bonus"][0] for r in range(3)]
        S.spin(e, self.NOW, 100, "b1", picks=bonus_pos, lucky_roll=5)
        self.assertEqual(e["slots"]["free"], S.FREE_SPINS_PER_BONUS)
        bal = e["balance"]
        out = S.spin(e, self.NOW, 100, "f1", picks=[0, 1, 2], lucky_roll=5)
        self.assertEqual(out["stake"], 0)
        self.assertEqual(out["row"]["payout"], 0)
        self.assertEqual(e["balance"], bal)
        self.assertEqual(e["slots"]["free"], S.FREE_SPINS_PER_BONUS - 1)

    def test_history_capped_at_20(self):
        e = econ(10**6)
        for i in range(25):
            S.spin(e, self.NOW, 1, f"h{i}", picks=[0, 1, 2], lucky_roll=5)
        self.assertEqual(len(S.view(e)["history"]), S.HISTORY_MAX)
        self.assertEqual(S.view(e)["stats"]["games"], 25)

    def test_view_is_restored_after_refresh(self):
        e = econ(1000)
        S.spin(e, self.NOW, 10, "x1", picks=[3, 4, 5], lucky_roll=5)
        v = S.view(e)
        self.assertEqual(v["last"]["id"], "x1")
        self.assertIn("strips", v)

    def test_view_hides_result_before_spin(self):
        e = econ(1000)
        v = S.view(e)
        self.assertIsNone(v["last"])


class AchievementTests(unittest.TestCase):
    def done(self, e, aid):
        return next(a["done"] for a in S.achievements(e) if a["id"] == aid)

    def test_first_spin_and_master_and_collector(self):
        e = econ(10**9)
        S.spin(e, 1.0, 1, "a", picks=[0, 0, 0], lucky_roll=5)
        self.assertTrue(self.done(e, "slot_first"))
        self.assertFalse(self.done(e, "slot_collector"))
        # все символы появились — коллекционер
        seen_positions = {}
        s = S.strips()
        for sym in S.REEL_COUNTS:
            for r in range(3):
                seen_positions.setdefault(sym, (r, s[r].index(sym)))
        for i, sym in enumerate(S.REEL_COUNTS):
            r, p = seen_positions[sym]
            picks = [0, 0, 0]
            picks[r] = p
            S.spin(e, 2.0 + i, 1, f"c{i}", picks=picks, lucky_roll=5)
        self.assertTrue(self.done(e, "slot_collector"))

    def test_new_achievements_once(self):
        e = econ(10**9)
        pos = [[i for i, x in enumerate(S.strips()[r]) if x == "seven"][0] for r in range(3)]
        S.spin(e, 1.0, 1, "t", picks=pos, lucky_roll=5)
        first = S.new_achievements(e)
        self.assertIn("🎰 Первое вращение", first)
        self.assertEqual(S.new_achievements(e), [])

    def test_empty_player_has_nothing(self):
        e = econ(5)
        self.assertFalse(any(a["done"] for a in S.achievements(e)))


if __name__ == "__main__":
    unittest.main()
